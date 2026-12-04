# -*- coding: utf-8 -*-
"""
重要节点框架 · 语义聚类模块
功能：自动把意思相近的细节节点归成一堆，生成 cluster 节点并连"属于"链接。
原理（轻量版，不依赖外部大模型）：
  1) 节点相似度 = 标签重合度 + 名称/正文的字符 bigram 重合度
  2) 贪心聚类：按相似度从高到低合并，超过阈值的归到同一簇
  3) 每个簇生成一个 cluster 节点，细节节点通过"属于"链接挂上去
"""
import re

import config
from knowledge_graph import KnowledgeGraph, gen_id, now_ts


def _bigrams(text):
    """字符二元组集合，用于文本相似度"""
    t = re.sub(r"\s+", "", text.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)} if len(t) > 1 else {t}


def node_similarity(n1, n2):
    """
    两个节点的相似度（0~1）：
    - 标签重合：各占 0.4
    - 名称+正文 bigram Jaccard：各占 0.3
    """
    tags1, tags2 = set(n1.get("tags", [])), set(n2.get("tags", []))
    tag_score = 0.0
    if tags1 or tags2:
        tag_score = len(tags1 & tags2) / len(tags1 | tags2) if tags1 | tags2 else 0.0

    def _jac(a, b):
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)

    name_jac = _jac(_bigrams(n1.get("name", "")), _bigrams(n2.get("name", "")))
    body_jac = _jac(_bigrams(n1.get("content", "")), _bigrams(n2.get("content", "")))
    return 0.5 * tag_score + 0.25 * name_jac + 0.25 * body_jac


class ClusterEngine:
    """
    语义聚类引擎：跑在 KnowledgeGraph 之上。
    """

    def __init__(self, graph, threshold=config.CLUSTER_THRESHOLD):
        self.g = graph
        self.threshold = threshold  # 相似度阈值，越高分得越细

    def run(self, refresh=True):
        """
        对全部 leaf 节点聚类。
        refresh=True 时先清掉旧簇节点与其"属于"链接，再重新生成。
        返回: [(cluster_id, [leaf_ids...]), ...]
        """
        if refresh:
            self._clear_clusters()

        leaves = [n for n in self.g.nodes.values() if n["type"] == "leaf"]
        if not leaves:
            return []

        n = len(leaves)
        sims = []
        for i in range(n):
            for j in range(i + 1, n):
                s = node_similarity(leaves[i], leaves[j])
                if s >= self.threshold:
                    sims.append((s, leaves[i]["id"], leaves[j]["id"]))
        sims.sort(reverse=True)

        # 并查集：把相似节点归堆
        parent = {node["id"]: node["id"] for node in leaves}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for _, a, b in sims:
            union(a, b)

        groups = {}
        for leaf in leaves:
            groups.setdefault(find(leaf["id"]), []).append(leaf["id"])

        # 生成簇节点 + 链接
        result = []
        for root, ids in groups.items():
            if len(ids) < 2:
                continue  # 单个节点不成簇，先不归堆
            cid = self.g.add_node(
                name="自动簇", ntype="cluster",
                content="语义聚类自动生成的簇",
                source="语义聚类", confidence=0.8,
            )
            for lid in ids:
                self.g.add_edge(lid, cid, relation="属于", strength=0.8)
                self.g.nodes[lid]["cluster_id"] = cid
            self.g.nodes[cid]["name"] = "簇：" + " / ".join(
                self.g.nodes[i]["name"][:6] for i in ids
            )
            result.append((cid, ids))
        return result

    def _clear_clusters(self):
        """清掉自动簇节点及其链接（只动 source=语义聚类 的 cluster 节点）"""
        auto = [n["id"] for n in self.g.nodes.values()
                if n["type"] == "cluster" and n.get("source") == "语义聚类"]
        for cid in auto:
            self.g.delete_node(cid)


# ================= Demo =================
if __name__ == "__main__":
    demo_path = "demo_cluster.json"
    import os as _os
    if _os.path.exists(demo_path):
        _os.remove(demo_path)
    g = KnowledgeGraph(demo_path)

    # 造一批更真实的中文细节节点（带标签）
    seeds = [
        ("露露喜欢看直播", "B站直播相关", ["直播", "B站"]),
        ("关注了很多主播", "日常娱乐", ["直播", "主播"]),
        ("经常在直播间发弹幕", "互动习惯", ["直播", "弹幕"]),
        ("喜欢画图展示想法", "可视化相关", ["画图", "可视化"]),
        ("想学绘画技巧", "个人爱好", ["画图", "绘画"]),
        ("经常聊语义聚类", "框架机制讨论", ["框架", "聚类"]),
        ("讨论分层传播机制", "框架机制讨论", ["框架", "传播"]),
        ("研究注意力机制", "框架机制讨论", ["框架", "注意力"]),
    ]
    for name, content, tags in seeds:
        g.add_node(name, ntype="leaf", content=content, source="对话摘录",
                   tags=tags, confidence=0.85)

    engine = ClusterEngine(g, threshold=config.CLUSTER_THRESHOLD)
    clusters = engine.run()

    print("=== 聚类结果 ===")
    for cid, ids in clusters:
        names = [g.nodes[i]["name"] for i in ids]
        print(f"\n簇节点: {g.nodes[cid]['name']}")
        for nm in names:
            print(f"  - {nm}")

    print("\n=== 图结构 ===")
    for e in g.edges.values():
        src, dst = g.nodes.get(e["source_id"]), g.nodes.get(e["target_id"])
        print(f"  {src['name']} -({e['relation']})-> {dst['name']}")

    g.save()
    print("\n已保存到", demo_path)
