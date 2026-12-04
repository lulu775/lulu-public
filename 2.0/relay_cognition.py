# -*- coding: utf-8 -*-
"""
自适应认知机制 v1.3 · 节点自组织引擎
=====================================
核心转变：从「外部计算器」到「节点自组织」，没有任何机制站在图外面。

链路（从头到尾没有中央打分器）：
  输入刺激
    → 各节点自发响应（感受野判断，超阈值者被点燃，数量不预设）
    → 激活沿边扩散（边=弹簧，连接长度=关联强度，传播即衰减）
    → 相关性差距过大的节点之间自动长出中继器(relay)接力
    → 中间值是用出来的：成功中转上调、失败下调（突触强化/弱化）
    → 成功中转缩短两端直连边长，短到阈值 → 中继器功成身退被回收
    → 被激活节点内容聚合 → 反应
    → 全部响应不足 → 新概念入网（弱边挂靠）

设计对照（见 设计思路.md）：
  - 以节点为中心，没有中央计算器
  - 边是弹簧：连接长度 = 关联强度，传播即衰减
  - 中间节点 = 会自愈的临时桥梁
"""
import json
import math
import os
import uuid
from collections import deque
from datetime import datetime

from semantic_eye import SemanticEye


def now_ts():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def gen_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _attenuation(length, lam=0.35):
    """边=弹簧：信号过边能量乘衰减系数，边长越长衰减越大"""
    return math.exp(-lam * max(length, 0.0))


class RelayCognition:
    """
    节点自组织认知引擎。

    节点类型：
      leaf / cluster / abstract : 内容节点（参与响应与聚合）
      relay                    : 中继器（只路由，不存内容，不参与响应）

    边字段：
      length : 连接长度，= 关联强度（越短关联越强），传播衰减依据
      hits   : 该边被成功走过的次数（关联强化的证据）
    """

    def __init__(self, path="demo_cluster.json",
                 eye=None,                    # v2.0 语义眼睛：None=字符模式(兼容v1.x)，传 SemanticEye(vector)=向量模式
                 response_threshold=0.34,     # 感受野响应阈值：超它=被点燃
                 activation_threshold=0.15,   # 激活扩散阈值：能量低于它不响应
                 relay_gap=2.5,               # 直连边超过此长度=差距过大→长中继器
                 relay_retire=1.25,           # 直连边缩到比它还短→中继器功成身退
                 lam=0.35,                    # 边衰减系数
                 relay_gain=0.18,             # 中转成功时中间值上调量
                 relay_penalty=0.10,          # 中转失败时中间值下调量
                 edge_shrink=0.88,            # 每次成功中转直连边长缩短比例
                 bridge_factor=0.8,           # 成桥直连长度 = relay_gap * 此系数
                 relay_hits_to_bridge=3,      # 无直连时中转满几次建立直连
                 relay_idle_ticks=5,          # 中继器闲置多少轮未被借道 → 衰老回收
                 new_node_bias=1.2,           # 新概念弱边长度系数(长=弱关联)
                 importance_growth=0.02,      # 每次被激活时重要性成长量
                 response_bonus=0.15,         # 自发响应里重要性的加成系数
                 relay_split=0.85,            # 长中继器拆链比例(两段短链=原长×此系数/2)
                 relay_min_half=0.6,          # 中继器半边最短长度下限
                 retire_floor_factor=0.7,     # 直连缩短下限 = relay_retire×此系数
                 new_node_weak_factor=3.0,    # 新概念弱边长度 = new_node_bias×此系数
                 node_confidence=0.8,         # 新节点初始置信度
                 node_weight=0.5,             # 新节点初始权重
                 relay_confidence=0.5,        # 中继器初始置信度
                 relay_weight=0.3,            # 中继器初始权重
                 relay_importance=0.05,       # 中继器初始重要性
                 ):
        self.path = path
        self.response_threshold = response_threshold
        self.activation_threshold = activation_threshold
        self.relay_gap = relay_gap
        self.relay_retire = relay_retire
        self.lam = lam
        self.relay_gain = relay_gain
        self.relay_penalty = relay_penalty
        self.edge_shrink = edge_shrink
        self.bridge_factor = bridge_factor
        self.relay_hits_to_bridge = relay_hits_to_bridge
        self.relay_idle_ticks = relay_idle_ticks
        self.new_node_bias = new_node_bias
        self.importance_growth = importance_growth
        self.response_bonus = response_bonus
        self.relay_split = relay_split
        self.relay_min_half = relay_min_half
        self.retire_floor_factor = retire_floor_factor
        self.new_node_weak_factor = new_node_weak_factor
        self.node_confidence = node_confidence
        self.node_weight = node_weight
        self.relay_confidence = relay_confidence
        self.relay_weight = relay_weight
        self.relay_importance = relay_importance

        self.nodes = {}
        self.edges = {}
        self.events = []          # 本轮事件日志（每次 feed 重置）
        self._tick = 0            # 轮次时钟（feed 次数），中继器闲置衰老的时间单位
        self.eye = eye if eye is not None else SemanticEye(mode="char")
        self._load()

    # ================= 存储 =================
    def save(self, path=None):
        path = path or self.path
        data = {
            "meta": {
                "version": "0.3.0",
                "updated_at": now_ts(),
                "node_count": len(self.nodes),
                "edge_count": len(self.edges),
                "source": "relay_cognition(v1.3 节点自组织)",
            },
            "nodes": list(self.nodes.values()),
            "edges": list(self.edges.values()),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"[warn] 读取失败({e})，以空图启动")
            return
        for n in data.get("nodes", []):
            n.setdefault("importance", 0.1)
            n.setdefault("excitation", 0.0)
            n.setdefault("relay_hits", 0)
            n.setdefault("relay_value", None)
            n.setdefault("endpoints", None)
            self.nodes[n["id"]] = n
        for e in data.get("edges", []):
            if "length" not in e:
                e["length"] = round((1.0 - e.get("strength", 0.5)) * 3.0, 3)
            e.setdefault("hits", 0)
            self.edges[e["id"]] = e

    # ================= 基础查询 =================
    def get_edge(self, a, b):
        for e in self.edges.values():
            if {e["source_id"], e["target_id"]} == {a, b}:
                return e
        return None

    def neighbors(self, nid):
        return [(e["source_id"] if e["target_id"] == nid else e["target_id"], e)
                for e in self.edges.values()
                if e["source_id"] == nid or e["target_id"] == nid]

    def is_relay(self, nid):
        n = self.nodes.get(nid)
        return bool(n) and n.get("type") == "relay"

    def content_nodes(self):
        return {nid: n for nid, n in self.nodes.items() if not self.is_relay(nid)}

    def bfs_component(self, start):
        """start 所在连通分量（整图上）"""
        comp = set()
        q = deque([start])
        while q:
            nid = q.popleft()
            if nid in comp:
                continue
            comp.add(nid)
            for nb, _ in self.neighbors(nid):
                if nb not in comp:
                    q.append(nb)
        return comp

    # ================= 节点/边 增删 =================
    def add_node(self, name, ntype="leaf", content="", tags=None, source="",
                 importance=0.1):
        nid = gen_id("N")
        node = {
            "id": nid, "name": name, "type": ntype, "content": content,
            "source": source, "tags": tags or [], "confidence": self.node_confidence,
            "weight": self.node_weight, "usage_count": 0, "last_active": now_ts(),
            "status": "active", "importance": importance,
            "excitation": 0.0, "created_at": now_ts(),
            "relay_hits": 0, "relay_value": None, "endpoints": None,
        }
        self.nodes[nid] = node
        return nid

    def add_relay(self, a, b, value):
        """长中继器：把一条长弱链拆成两段短链"""
        rid = gen_id("R")
        node = {
            "id": rid,
            "name": f"中继[{self.nodes[a]['name'][:5]}|{self.nodes[b]['name'][:5]}]",
            "type": "relay", "content": "", "source": "自动生长",
            "tags": [], "confidence": self.relay_confidence, "weight": self.relay_weight,
            "usage_count": 0, "last_active": now_ts(), "status": "active",
            "importance": self.relay_importance, "excitation": 0.0, "created_at": now_ts(),
            "relay_hits": 0, "relay_value": value, "endpoints": [a, b],
            "last_borrowed": self._tick,   # 出生轮次 = 从未被借道
        }
        self.nodes[rid] = node
        base = self.get_edge(a, b)
        gap = base["length"] if base else self.relay_gap
        half = max(gap * self.relay_split / 2.0, self.relay_min_half)
        self.add_edge(a, rid, length=half)
        self.add_edge(rid, b, length=half)
        return rid

    def add_edge(self, a, b, length=1.0):
        eid = gen_id("E")
        edge = {
            "id": eid, "source_id": a, "target_id": b,
            "relation": "关联", "length": round(length, 3),
            "hits": 0, "created_at": now_ts(),
        }
        self.edges[eid] = edge
        return eid

    def delete_node(self, nid):
        if nid not in self.nodes:
            return False
        del self.nodes[nid]
        for eid in [e for e, ed in self.edges.items()
                    if ed["source_id"] == nid or ed["target_id"] == nid]:
            del self.edges[eid]
        return True

    # ================= ① 节点自发响应 =================
    def node_response(self, nid, stimulus):
        """
        每个节点按自己的感受野(tags+name+content)判断刺激跟自己有关吗。
        返回响应强度 0~1。语义：节点自己放电，不是外部打分。

        v2.0 升级：感受野的"尺子"从写死的字符重合率换成可插拔的
        SemanticEye —— char 模式行为与 v1.x 完全一致；vector 模式
        按向量语义距离度量，认得同义词（"直播"能点着"开播"节点）。
        """
        n = self.nodes[nid]
        if self.is_relay(nid) or n.get("status") == "dormant":
            return 0.0
        text = "".join(n.get("tags", [])) + n["name"] + n.get("content", "")
        if not stimulus:
            return 0.0
        raw = self.eye.measure(stimulus, text)
        return min(1.0, raw + n.get("importance", 0.0) * self.response_bonus)

    def respond_pool(self, stimulus):
        """输入刺激 → 所有节点自发响应，超阈值的全部被点燃（不钦点种子）"""
        return {nid: self.node_response(nid, stimulus)
                for nid in self.content_nodes()
                if self.node_response(nid, stimulus) >= self.response_threshold}

    # ================= ② 激活扩散（边=弹簧） =================
    def spread(self, pool):
        """
        从点火池扩散：能量沿边传播，每过一条边乘衰减(边长决定)。
        多个信号汇聚时加权求和。低于激活阈值的不响应。
        返回 energy(所有收到能量的节点), log
        """
        energy = {nid: r for nid, r in pool.items()}
        fired = set()
        queue = deque([(nid, e) for nid, e in energy.items()])
        log = []
        while queue:
            nid, e = queue.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            for nb, edge in self.neighbors(nid):
                send = e * _attenuation(edge["length"], self.lam)
                if send < self.activation_threshold:
                    continue
                energy[nb] = energy.get(nb, 0.0) + send
                edge["hits"] += 1
                log.append((nb, energy[nb],
                            f"来自[{self.nodes[nid]['name'][:6]}] 边长{edge['length']} 传{send:.3f}"))
                queue.append((nb, energy[nb]))
        return energy, log

    # ================= ③ 中继器：生长 / 修正 / 退役 =================
    def _grow_relay_if_needed(self, pool):
        """
        中继器生长：同一刺激点燃的节点分属不同连通分量（=相关性差距过大，
        没有路或路太长）→ 自动长出中继器接力。每对分量只长一个桥。
        """
        # 池内节点按连通分量分组，每分量取响应最高者为代表
        reps = []
        seen = set()
        for nid in pool:
            if nid in seen:
                continue
            comp = self.bfs_component(nid)
            seen |= comp
            rep = max(comp, key=lambda x: pool.get(x, 0.0))
            reps.append(rep)
        for i in range(len(reps)):
            for j in range(i + 1, len(reps)):
                a, b = reps[i], reps[j]
                edge = self.get_edge(a, b)
                if edge and edge["length"] <= self.relay_gap:
                    continue  # 路已通，不需要桥
                if any(n.get("type") == "relay" and
                       set(n.get("endpoints", [])) == {a, b}
                       for n in self.nodes.values()):
                    continue  # 已有桥
                if edge:
                    val = round(_attenuation(edge["length"], self.lam), 3)
                    gap_desc = f"直连边长{edge['length']}"
                else:
                    val = round(_attenuation(self.relay_gap, self.lam), 3)
                    gap_desc = "无直连"
                rid = self.add_relay(a, b, value=val)
                self.events.append(
                    f"  [中继-生长] [{self.nodes[a]['name'][:6]}] 与 [{self.nodes[b]['name'][:6]}] "
                    f"{gap_desc}、差距过大 → 长出中继器{rid[:8]}，初始中间值={val}")

    def _relay_learn(self, relay_id, success):
        """
        中间值是用出来的：信号借道中转后，
          下游被成功激活 → 中间值上调（这条路好走）
          没帮上忙        → 中间值下调（这条路不好走）
        成功中转还会缩短两端直连边长（关联被强化）；无直连则攒次数成桥。
        """
        r = self.nodes.get(relay_id)
        if not r or r.get("type") != "relay":
            return
        a, b = r.get("endpoints", [None, None])
        if success:
            r["relay_value"] = round(r.get("relay_value", 0.0) + self.relay_gain, 3)
            r["relay_hits"] += 1
            r["last_borrowed"] = self._tick   # 被借道，刷新"最近使用"
            edge = self.get_edge(a, b) if a and b else None
            if edge:
                edge["length"] = round(max(edge["length"] * self.edge_shrink,
                                           self.relay_retire * self.retire_floor_factor), 3)
                self.events.append(
                    f"  [中继-强化] {relay_id[:8]} 中转成功(第{r['relay_hits']}次)，"
                    f"中间值→{r['relay_value']}，两端直连边长→{edge['length']}")
            elif r["relay_hits"] >= self.relay_hits_to_bridge:
                new_len = round(self.relay_gap * self.bridge_factor, 3)
                self.add_edge(a, b, length=new_len)
                self.events.append(
                    f"  [中继-成桥] {relay_id[:8]} 中转满{r['relay_hits']}次，"
                    f"两端建立直连边(长{new_len})——桥把路修通了")
        else:
            r["relay_value"] = round(max(r.get("relay_value", 0.0) - self.relay_penalty, 0.0), 3)

    def _retire_relay(self, relay_id, reason):
        self.events.append(f"  [中继-退役] {relay_id[:8]} {reason} → 回收")
        self.delete_node(relay_id)

    def _check_relay_lifecycle(self):
        """
        中继器生命周期（两种死法）：
          1. 功成身退：直连边已经够短（绕桥不如直走）→ 强化完成，回收
          2. 闲置衰老：长期没被借道（last_borrowed 距今 ≥ relay_idle_ticks）
             → 这条桥没人走，跟普通记忆一样自然老化，回收
        """
        for rid in [rid for rid, n in self.nodes.items() if n.get("type") == "relay"]:
            r = self.nodes[rid]
            a, b = r.get("endpoints", [None, None])
            edge = self.get_edge(a, b) if a and b else None
            if edge and edge["length"] <= self.relay_retire:
                self._retire_relay(rid, "直连已缩到最短")
                continue
            idle = self._tick - r.get("last_borrowed", self._tick)
            if idle >= self.relay_idle_ticks:
                self.events.append(
                    f"  [中继-闲置] {rid[:8]} 已{idle}轮无人借道 → 衰老回收")
                self.delete_node(rid)

    # ================= ④ 新概念入网 =================
    def _new_concept(self, stimulus, tags=None):
        """全部响应不足 → 新概念入网：新节点 + 弱边挂靠到响应最高的旧节点"""
        # 先找挂靠目标（必须排除还没创建的新节点自己，避免自环）
        best, best_r = None, 0.0
        for nid0 in self.content_nodes():
            r = self.node_response(nid0, stimulus)
            if r > best_r:
                best, best_r = nid0, r
        nid = self.add_node(
            name=stimulus if len(stimulus) <= 12 else stimulus[:12] + "…",
            content="新概念入网（弱挂靠）", source="输入刺激",
            tags=tags or [stimulus], importance=0.1)
        if best and best_r > 0:
            self.add_edge(nid, best, length=self.new_node_bias * self.new_node_weak_factor)
            self.events.append(
                f"  [新概念-入网] 「{stimulus}」无人响应 → 新节点{nid[:8]}，"
                f"弱边挂靠到[{self.nodes[best]['name'][:8]}]")
        else:
            self.events.append(f"  [新概念-入网] 「{stimulus}」→ 新节点{nid[:8]}（图中无任何近似概念）")
        return nid

    # ================= ⑤ 聚合反应 =================
    def _compose(self, stimulus, activated):
        """被激活的内容节点聚合 → 自然语言反应（规则模板）。relay 不参与。"""
        items = []
        for nid, e in activated.items():
            n = self.nodes.get(nid)
            if not n or self.is_relay(nid) or n.get("status") == "dormant":
                continue
            items.append((nid, e, n))
        items.sort(key=lambda x: -x[1])
        if not items:
            return f"「{stimulus}」这个我好像还没听你聊过诶，多跟我说说？"
        top = items[0][2]
        name = top["name"].replace("+", "、").replace("抽象:", "").replace("簇:", "")
        if top["type"] == "abstract":
            return f"说到「{stimulus}」，我记得你把{name}这些串成了一条主线，一提就想起来了。"
        if top["type"] == "cluster":
            return f"嗯，「{stimulus}」你以前聊过一整个话题堆，像{name}，我都归一块儿了。"
        extra = ""
        if len(items) > 1:
            extra = f" 对了，你之前还聊过{items[1][2]['name'].replace('+', '、')}。"
        return f"我记得你提过{name}，这次又说到「{stimulus}」，是又有新想法啦？{extra}"

    # ================= 主入口 =================
    def feed(self, stimulus, tags=None, learn=True):
        """
        喂一条输入刺激，走完整条链路：
        响应 → 扩散 → 中继生长/学习/退役 → 新概念入网 → 聚合反应
        返回 (reply, activated, log, pool)
        """
        self.events = [f"[输入] 「{stimulus}」"]
        self._tick += 1
        pool = self.respond_pool(stimulus)
        if not pool:
            self._new_concept(stimulus, tags)
            reply = self._compose(stimulus, {})
            activated = {}
            log = []
        else:
            energy, log = self.spread(pool)
            activated = {k: v for k, v in energy.items()
                         if v >= self.activation_threshold}
            # 1) 差距过大 → 长中继器
            self._grow_relay_if_needed(pool)
            # 2) 借道学习：本轮收到能量的中继器按成败修正中间值
            for nid, e in energy.items():
                if self.is_relay(nid):
                    self._relay_learn(nid, success=e >= self.activation_threshold)
            # 3) 生命周期检查：功成身退 / 闲置衰老
            self._check_relay_lifecycle()
            # 4) 记录使用（复习）+ 重要性成长
            for nid in activated:
                n = self.nodes.get(nid)
                if n and not self.is_relay(nid):
                    n["usage_count"] += 1
                    n["last_active"] = now_ts()
                    n["importance"] = round(min(1.0, n.get("importance", 0.1) + self.importance_growth), 3)
            reply = self._compose(stimulus, activated)
        if learn:
            self.save()
        return reply, activated, log, pool


# ================= 演示 =================
if __name__ == "__main__":
    print("自适应认知机制 v1.3 · 节点自组织引擎（模块自检）")
    g = RelayCognition("demo_v13_graph.json")
    print(f"节点 {len(g.nodes)} 个，边 {len(g.edges)} 条")
