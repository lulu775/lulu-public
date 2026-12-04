# -*- coding: utf-8 -*-
"""
重要节点框架 · 分层传播（激活扩散 最小版）
类神经元模型：
  - 节点 = 神经元，链接 = 突触（带 strength）
  - 从起点点火(能量=1.0)，信号沿所有相连突触扩散
  - 每经过一条边能量 = 原能量 * strength（衰减）
  - 多个信号汇聚到同一节点时加权求和
  - 能量低于 threshold 的节点不响应，高于的激活并继续外传
"""
import json
import os
from collections import deque

import config


class SpreadingActivation:
    def __init__(self, path="demo_cluster.json", threshold=config.ATTN_THRESHOLD,
                 decay=config.ATTN_DECAY):
        """
        threshold: 激活阈值（能量低于它不响应）
        decay:     全局衰减系数（1.0 表示只按突触强度衰减）
        """
        self.path = path
        self.threshold = threshold
        self.decay = decay
        self.nodes = {}
        self.edges = []
        self.adj = {}  # node_id -> [(neighbor_id, strength)]
        self._load()

    def _load(self):
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for n in data["nodes"]:
            self.nodes[n["id"]] = n
        for e in data["edges"]:
            self.edges.append(e)
            self.adj.setdefault(e["source_id"], []).append((e["target_id"], e["strength"]))
            self.adj.setdefault(e["target_id"], []).append((e["source_id"], e["strength"]))

    def fire(self, start_id, initial=1.0):
        """
        从 start_id 点火，返回:
          activated: {node_id: 最终能量}
          history:   传播过程中每个节点的能量事件列表
        """
        if start_id not in self.nodes:
            return {}, []

        energy = {start_id: initial}   # 每个节点当前累计能量
        fired = set()                  # 已经点火扩散过的节点
        queue = deque([(start_id, initial)])
        history = [(start_id, initial, "点火")]

        while queue:
            nid, e = queue.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            for (nb, strength) in self.adj.get(nid, []):
                send = e * strength * self.decay   # 衰减
                if send < self.threshold:
                    continue                       # 太弱，传不动了
                energy[nb] = energy.get(nb, 0.0) + send   # 加权求和
                history.append((nb, energy[nb], f"收到来自[{nid}]的 {send:.2f}"))
                queue.append((nb, energy[nb]))

        # 阈值截断：只保留最终超过阈值的激活节点
        activated = {k: round(v, 3) for k, v in energy.items() if v >= self.threshold}
        return activated, history

    def save_usage(self, activated_ids):
        """把被激活节点的使用次数 +1，落盘（给遗忘曲线用）"""
        changed = False
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for n in data["nodes"]:
            if n["id"] in activated_ids:
                n["usage_count"] = n.get("usage_count", 0) + 1
                changed = True
        if changed:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        return changed


# ================= Demo =================
if __name__ == "__main__":
    sa = SpreadingActivation("demo_cluster.json", threshold=0.25)

    # 找一条真实起点：直播簇里的一个细节节点
    start = None
    for n in sa.nodes.values():
        if n["name"] == "经常在直播间发弹幕":
            start = n["id"]
            break

    print("=== 点火节点 ===", sa.nodes[start]["name"], f"({start})")
    print(f"激活阈值 = {sa.threshold}\n")

    activated, history = sa.fire(start)

    print("=== 传播过程 ===")
    for nid, e, note in history:
        nm = sa.nodes[nid]["name"][:12]
        print(f"  [{nid[:8]}] {nm:<12} 能量={e:.3f}  {note}")

    print("\n=== 最终激活节点 ===")
    for nid, e in sorted(activated.items(), key=lambda x: -x[1]):
        n = sa.nodes[nid]
        print(f"  {n['name']:<16} 类型={n['type']:<7} 能量={e}")

    # 更新使用次数并落盘
    sa.save_usage(activated.keys())
    print("\n已更新激活节点的 usage_count 并落盘")
