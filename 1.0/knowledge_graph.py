# -*- coding: utf-8 -*-
"""
重要节点框架 · 存储层（JSON 起步版）
知识模型：显式图结构 —— 节点(node) + 链接(edge)，JSON 落盘。
"""
import json
import os
import time
import uuid
from datetime import datetime


def now_ts():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def gen_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


class KnowledgeGraph:
    """
    一张显式知识图：nodes + edges。
    节点类型：leaf 细节 / cluster 聚类 / abstract 抽象
    链接关系：属于 / 引用 / 相关
    """

    def __init__(self, path="knowledge.json"):
        self.path = path
        self.nodes = {}   # id -> node dict
        self.edges = {}   # id -> edge dict
        self._load()

    # ---------- 落盘 ----------
    def save(self):
        data = {
            "meta": {
                "version": "0.1.0",
                "updated_at": now_ts(),
                "node_count": len(self.nodes),
                "edge_count": len(self.edges),
            },
            "nodes": list(self.nodes.values()),
            "edges": list(self.edges.values()),
        }
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return self.path

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for n in data.get("nodes", []):
                self.nodes[n["id"]] = n
            for e in data.get("edges", []):
                self.edges[e["id"]] = e
        except Exception as e:
            print(f"[warn] 读取失败({e})，以空图启动")

    # ---------- 节点 CRUD ----------
    def add_node(self, name, ntype="leaf", content="", source="", tags=None,
                 confidence=1.0):
        """新建一个节点（type: leaf/cluster/abstract）"""
        nid = gen_id("N")
        node = {
            "id": nid,
            "name": name,
            "type": ntype,
            "content": content,
            "source": source,
            "tags": tags or [],
            "confidence": confidence,
            "created_at": now_ts(),
            "updated_at": now_ts(),
            # 派生字段（机制层维护，起步先给默认值）
            "weight": 0.5,
            "usage_count": 0,
            "last_active": None,
            "cluster_id": None,
        }
        self.nodes[nid] = node
        return nid

    def get_node(self, nid):
        return self.nodes.get(nid)

    def update_node(self, nid, **fields):
        node = self.nodes.get(nid)
        if not node:
            return False
        allowed = {"name", "content", "source", "tags", "confidence"}
        for k, v in fields.items():
            if k in allowed:
                node[k] = v
        node["updated_at"] = now_ts()
        return True

    def delete_node(self, nid):
        """删节点，同时删掉所有连到它的链接"""
        if nid not in self.nodes:
            return False
        del self.nodes[nid]
        for eid in [e for e, ed in self.edges.items()
                    if ed["source_id"] == nid or ed["target_id"] == nid]:
            del self.edges[eid]
        return True

    def search_nodes(self, keyword=""):
        """按名称/内容/标签模糊搜索"""
        kw = keyword.lower()
        out = []
        for n in self.nodes.values():
            hay = (n["name"] + " " + n["content"] + " " + " ".join(n["tags"])).lower()
            if kw in hay:
                out.append(n)
        return out

    # ---------- 链接 CRUD ----------
    def add_edge(self, source_id, target_id, relation="相关", strength=0.5):
        if source_id not in self.nodes or target_id not in self.nodes:
            return None
        if source_id == target_id:
            return None
        eid = gen_id("E")
        edge = {
            "id": eid,
            "source_id": source_id,
            "target_id": target_id,
            "relation": relation,
            "strength": strength,
            "created_at": now_ts(),
        }
        self.edges[eid] = edge
        return eid

    def get_edges_of(self, nid):
        """一个节点的所有出/入链接"""
        return [e for e in self.edges.values()
                if e["source_id"] == nid or e["target_id"] == nid]

    def delete_edge(self, eid):
        return self.edges.pop(eid, None) is not None

    # ---------- 基础查询 ----------
    def neighbors(self, nid):
        """直接相连的邻居节点 id 列表"""
        out = []
        for e in self.edges.values():
            if e["source_id"] == nid:
                out.append(e["target_id"])
            elif e["target_id"] == nid:
                out.append(e["source_id"])
        return out

    def summary(self):
        return {
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "path": self.path,
            "updated_at": now_ts(),
        }


# ================= Demo =================
if __name__ == "__main__":
    demo_path = "demo_knowledge.json"
    if os.path.exists(demo_path):
        os.remove(demo_path)

    g = KnowledgeGraph(demo_path)

    # 建一条小知识网：3 个细节节点 -> 1 个聚类节点 -> 1 个抽象节点
    a1 = g.add_node("露露喜欢看直播", ntype="leaf", content="B站直播相关",
                    source="日常记录", tags=["直播", "B站"], confidence=0.9)
    a2 = g.add_node("常聊语义聚类话题", ntype="leaf", content="框架机制讨论",
                    source="对话摘录", tags=["框架"], confidence=0.8)
    a3 = g.add_node("喜欢画图展示想法", ntype="leaf", content="可视化相关",
                    source="对话摘录", tags=["画图"], confidence=0.7)
    m1 = g.add_node("兴趣簇", ntype="cluster", content="聚类节点示例",
                    source="自动归堆", confidence=0.9)
    top = g.add_node("抽象知识节点", ntype="abstract", content="顶层概括",
                     source="多层归纳", confidence=0.95)

    g.add_edge(a1, m1, relation="属于", strength=0.9)
    g.add_edge(a2, m1, relation="属于", strength=0.8)
    g.add_edge(a3, m1, relation="属于", strength=0.7)
    g.add_edge(m1, top, relation="归纳", strength=0.95)

    # 查一个节点、找邻居、搜索
    print("=== 节点 ===")
    for n in g.nodes.values():
        print(f"  {n['id']} [{n['type']}] {n['name']}  权重={n['weight']}")
    print("=== 链接 ===")
    for e in g.edges.values():
        print(f"  {e['source_id']} -({e['relation']})-> {e['target_id']}  强度={e['strength']}")

    print("\n=== 邻居(兴趣簇) ===", g.neighbors(m1))
    print("=== 搜索 '画图' ===", [n["name"] for n in g.search_nodes("画图")])

    # 删除测试
    g.delete_node(a3)
    print("\n=== 删掉一个细节节点后 ===")
    print(" 节点数:", len(g.nodes), " 链接数:", len(g.edges))

    # 落盘
    g.save()
    print("\n=== 已落盘 ===", g.summary())

    # 重新加载验证
    g2 = KnowledgeGraph(demo_path)
    print(" 重新加载节点数:", len(g2.nodes), " 链接数:", len(g2.edges))
