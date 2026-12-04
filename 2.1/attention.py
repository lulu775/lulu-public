# -*- coding: utf-8 -*-
"""
重要节点框架 · 注意力机制（方向盘 · 最小版）
在激活扩散（spread.py）的基础上加注意力：

  - 注意力 = 查询(意图)驱动的相关性打分
      relevance(节点, 查询) = 查询字符在节点文本(tags+name+content)中的覆盖度
  - hard mask : 相关性低于 min_rel 的节点被抑制，完全不响应
  - soft gate : 每条突触的传播量 × 目标节点相关性，不相关路径自然衰减
  - 点火点也可由注意力选出：相关性最高的节点最先被"注意到"

演示里额外加了几条跨簇长程弱连接（只存在内存，不改数据文件），
用来模拟真实网络中"信号会从无关路径漏出去"的噪音场景，
正好突出注意力把传播"按住"在相关子图里的作用。
"""
import json
from collections import deque

import config
from semantic_eye import SemanticEye


class AttentionSpreading:
    def __init__(self, path="demo_cluster.json", threshold=config.ATTN_THRESHOLD,
                 decay=config.ATTN_DECAY,
                 eye=None):   # v2.0 语义眼睛：None=字符模式(兼容旧演示)，传 SemanticEye(vector)=向量模式
        self.path = path
        self.threshold = threshold
        self.decay = decay
        self.eye = eye if eye is not None else SemanticEye(mode="char")
        self.nodes = {}
        self.edges = []
        self.adj = {}
        self._load()
        self._add_long_edges()  # 演示用：跨簇长程弱连接

    def _load(self):
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for n in data["nodes"]:
            self.nodes[n["id"]] = n
        for e in data["edges"]:
            self.edges.append(e)
            self._link(e["source_id"], e["target_id"], e["strength"])

    def _link(self, a, b, strength):
        self.adj.setdefault(a, []).append((b, strength))
        self.adj.setdefault(b, []).append((a, strength))

    def _add_long_edges(self):
        """跨簇长程弱连接：模拟真实网络中节点会跨簇相连（数据只存内存）"""
        name2id = {n["name"]: n["id"] for n in self.nodes.values()}
        pairs = [
            ("经常在直播间发弹幕", "讨论分层传播机制", 0.45),
            ("喜欢画图展示想法", "研究注意力机制", 0.40),
            ("露露喜欢看直播", "喜欢画图展示想法", 0.35),
            ("想学绘画技巧", "讨论分层传播机制", 0.35),
        ]
        for a, b, s in pairs:
            if a in name2id and b in name2id:
                self._link(name2id[a], name2id[b], s)

    # ---------- 注意力打分 ----------
    def relevance(self, nid, query):
        """查询(意图) vs 节点文本(tags+name+content) 的相关度 -> 0~1"""
        n = self.nodes[nid]
        text = "".join(n.get("tags", [])) + n["name"] + n.get("content", "")
        if not query:
            return 1.0
        return round(self.eye.measure(query, text), 3)

    def attention_map(self, query):
        """返回 {node_id: relevance}"""
        return {nid: self.relevance(nid, query) for nid in self.nodes}

    # ---------- 带注意力的传播 ----------
    def fire(self, start_id, query=None, min_rel=0.0, soft=True, initial=1.0):
        """
        start_id: 点火节点
        query   : 注意力查询；None = 无注意力(全放行)
        min_rel : hard mask 阈值，相关性低于它的节点被抑制
        soft    : 每条突触乘目标节点相关性作为门控
        """
        attn = {nid: 1.0 for nid in self.nodes} if query is None else self.attention_map(query)

        # 点火点若不在允许集合内，自动换到注意力最高的节点
        fired_start = start_id
        if attn[start_id] < min_rel:
            start_id = max(attn, key=lambda k: attn[k])

        energy = {start_id: initial}
        fired = set()
        queue = deque([(start_id, initial)])
        history = [(start_id, initial, "点火")]

        while queue:
            nid, e = queue.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            for nb, strength in self.adj.get(nid, []):
                if attn[nb] < min_rel:
                    continue  # hard mask：抑制
                gate = attn[nb] if soft else 1.0
                send = e * strength * self.decay * gate
                if send < self.threshold:
                    continue  # 太弱，传不动
                energy[nb] = energy.get(nb, 0.0) + send
                history.append(
                    (nb, energy[nb],
                     f"来自[{self.nodes[nid]['name'][:10]}] {send:.3f} 注意力{attn[nb]:.2f}")
                )
                queue.append((nb, energy[nb]))

        activated = {k: round(v, 3) for k, v in energy.items() if v >= self.threshold}
        return activated, history, attn, (start_id != fired_start)


def _name(at, nid):
    return at.nodes[nid]["name"]


# ================= Demo =================
if __name__ == "__main__":
    at = AttentionSpreading("demo_knowledge.json", threshold=0.25)

    name2id = {n["name"]: n["id"] for n in at.nodes.values()}
    start = name2id["经常在直播间发弹幕"]
    print("点火节点：经常在直播间发弹幕 | 激活阈值 = 0.25")
    print("(已注入 4 条跨簇弱连接模拟真实网络的噪音路径)\n")

    # ---------- 场景1：无注意力 ----------
    act1, _, _, _ = at.fire(start, query=None, min_rel=0.0, soft=False)
    print("【场景1】无注意力 —— 从直播节点点火")
    for nid, e in sorted(act1.items(), key=lambda x: -x[1]):
        print(f"  激活 {_name(at, nid)[:18]:<20} 能量={e}")
    print("  → 信号顺着弱连接漏到了其他簇（漏电）\n")

    # ---------- 场景2：有注意力（直播） ----------
    act2, hist2, attn2, swapped = at.fire(start, query="直播", min_rel=0.5, soft=True)
    print("【场景2】有注意力 query='直播' —— 从同一节点点火")
    for nid, e in sorted(act2.items(), key=lambda x: -x[1]):
        print(f"  激活 {_name(at, nid)[:18]:<20} 能量={e}  (注意力{attn2[nid]:.2f})")
    print("  → 注意力把信号按住，只留在直播相关子图里\n")

    # ---------- 场景3：方向盘转向（画图） ----------
    act3, _, attn3, swapped = at.fire(start, query="画图", min_rel=0.5, soft=True)
    print("【场景3】方向盘转向 query='画图' —— 同一点火节点")
    print(f"  (点火点注意力不足，自动换到注意力最高的节点)")
    for nid, e in sorted(act3.items(), key=lambda x: -x[1]):
        print(f"  激活 {_name(at, nid)[:18]:<20} 能量={e}  (注意力{attn3[nid]:.2f})")
    print("  → 注意力决定了这次'想什么'，传播路径整体转向")

    print("\n--- 各节点注意力打分（query='画图'） ---")
    for nid, r in sorted(attn3.items(), key=lambda x: -x[1]):
        if r > 0:
            print(f"  {_name(at, nid)[:18]:<20} relevance={r}")
