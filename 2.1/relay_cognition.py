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
import time
import uuid
from collections import deque
from datetime import datetime

from semantic_eye import SemanticEye


# ================= 写图锁（C3，2026-10-18） =================
# 为什么要锁：server.py(8765) / webui.py(8766) / run_v21.py 都能写同一张图，
# 各自持有一份全图副本、每个请求全量 save。原子写只保证"文件不会写坏"，
# 保证不了"两个人的改动不互相覆盖"。这里加一把跨进程写锁（.lock 文件），
# 并在覆盖前检查磁盘上的图是否在本次加载后被别人改过——只告警，不做自动合并。
_LOCK_TIMEOUT = 10.0      # 等锁最多几秒（一次全量 save 约 1.5s）
_LOCK_STALE = 120.0       # 锁文件超过这么久没删（进程崩了）→ 视为陈旧，接管


def _acquire_save_lock(path):
    """建 <图>.lock（O_CREAT|O_EXCL）；失败就等，超时/陈旧都有兜底。返回锁路径或 None。"""
    lock = path + ".lock"
    t0 = time.time()
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()} {time.time():.0f}".encode("ascii"))
            finally:
                os.close(fd)
            return lock
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                age = 0.0
            if age > _LOCK_STALE:
                try:
                    os.remove(lock)
                except OSError:
                    pass
                continue
            if time.time() - t0 > _LOCK_TIMEOUT:
                print(f"[warn] 等写图锁超过 {_LOCK_TIMEOUT:.0f}s，本次不锁直接写")
                return None
            time.sleep(0.05)


def _release_save_lock(lock):
    if lock:
        try:
            os.remove(lock)
        except OSError:
            pass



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
                 relay_gap=2.5,               # 直连边超过此长度=差距过大→长中继器；传 "auto" = 按全图边长分位数自适应
                 relay_retire=1.25,           # 直连边缩到比它还短→中继器功成身退
                 lam=0.35,                    # 边衰减系数
                 relay_gain=0.18,             # 中转成功时中间值上调量
                 relay_penalty=0.10,          # 中转失败时中间值下调量
                 edge_shrink=0.88,            # 每次成功中转直连边长缩短比例
                 bridge_factor=0.8,           # 成桥直连长度 = relay_gap * 此系数
                 relay_hits_to_bridge=3,      # 无直连时中转满几次建立直连
                 relay_idle_ticks=5,          # 中继器闲置多少轮未被借道 → 衰老回收
                 relay_gap_percentile=0.98,   # relay_gap="auto" 时取边长分布的哪个分位数
                 relay_retire_ratio=0.5,      # relay_retire = relay_gap × 此比例（保持原来 2.5→1.25 的比例）
                 relay_gap_floor=0.6,         # auto 门槛下限，防止小图把门槛算成 0
                 dormant_wake_factor=0.5,     # 休眠节点"待唤醒"：响应打折但仍可被强刺激唤醒
                 min_experience=6,            # 池里至少几条"经验"才算真懂（绝对条数，别用占比）
                 gap_sources=("对话", "检索"), # 什么算经验：聊过的 + 检索回流进来的
                 new_node_bias=1.2,           # 新概念弱边长度系数(长=弱关联)
                 importance_growth=0.02,      # 每次被激活时重要性成长量
                 response_bonus=0.15,         # 自发响应里重要性的加成系数
                 relay_split=0.85,            # 长中继器拆链比例(两段短链=原长×此系数/2)
                 relay_min_half=0.6,          # 中继器半边最短长度下限
                 retire_floor_factor=0.7,     # 直连缩短下限 = relay_retire×此系数
                 new_node_weak_factor=3.0,    # 新概念弱边长度 = new_node_bias×此系数
                 node_confidence=0.8,         # 新节点初始置信度
                 node_weight=0.5,             # 新节点初始权重
                 spread_norm_beta=0.0,        # 扩散的能量均分指数：0=老行为，1=每个节点把能量均分给出边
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
        self.spread_norm_beta = spread_norm_beta
        self.node_confidence = node_confidence
        self.node_weight = node_weight
        self.relay_confidence = relay_confidence
        self.relay_weight = relay_weight
        self.relay_importance = relay_importance

        self.nodes = {}
        self.edges = {}
        self._adj = {}            # nid -> [(邻居id, 边id)]，邻接索引
        self._pair = {}           # 排序后的 (a,b) -> 边id，查重/查边用
        self.events = []          # 本轮事件日志（每次 feed 重置）
        self._tick = 0            # 轮次时钟（feed 次数），中继器闲置衰老的时间单位
        self.eye = eye if eye is not None else SemanticEye(mode="char")
        self.relay_gap_percentile = relay_gap_percentile
        self.relay_retire_ratio = relay_retire_ratio
        self.relay_gap_floor = relay_gap_floor
        self.dormant_wake_factor = dormant_wake_factor
        self.relay_gap_info = None
        self.defer_save = False   # True = feed() 不落盘，由调用方统一存（见 feed 末尾）
        self._mtime_ns = None     # 加载时磁盘图的 mtime，写前用来发现"别人改过"
        self._stale_warned = False
        self.min_experience = min_experience
        self.gap_sources = tuple(gap_sources)
        self.last_pool_stats = {"size": 0, "conv_ratio": 0.0, "state": "unknown", "stimulus": ""}
        self.last_energy = {}     # 最近一次 feed 的全量能量（含没过阈值的），给 reception 复用，省一次重算
        self.last_pool = {}       # 最近一次 feed 的响应池（"她自己认出这句话的哪些词"），接住的局部闸要用
        self._load()
        self.relay_gap_info = self._calibrate_relay_gap()

    # ================= 存储 =================
    def save(self, path=None, pretty=False):
        """原子写：先写 .tmp 再 os.replace，写到一半崩了也不会毁掉主图。

        落盘格式（v2.3）：默认**紧凑**（无缩进、无多余空格）——13.5 MiB → 约 8 MiB，
        耗时减半。人可读性交给 `python graph_export.py`（导出成缩进版漂亮 JSON），
        想直接写漂亮版就传 pretty=True。

        C3（2026-10-18）：写之前先拿 <图>.lock（跨进程），并检查磁盘图的 mtime 是否
        在本次加载后被别人改过——改过就告警，避免"最后写者赢"把对方的改动静默吃掉。
        """
        path = path or self.path
        lock = _acquire_save_lock(path)
        try:
            # 只对"自己加载的那张图"做陈旧检测；存到别的路径（测试/导出）不适用
            if os.path.abspath(path) == os.path.abspath(self.path):
                try:
                    cur = os.stat(path).st_mtime_ns
                except OSError:
                    cur = None
                if cur and self._mtime_ns and cur != self._mtime_ns and not self._stale_warned:
                    self._stale_warned = True
                    print(f"[warn] {os.path.basename(path)} 在本次加载后已被别的进程改过"
                          f"（磁盘比内存新 {(cur - self._mtime_ns) / 1e9:+.1f}s）；"
                          f"本次覆盖会丢掉对方的改动")
            data = {
                "meta": {
                    "version": "0.3.1",
                    "updated_at": now_ts(),
                    "node_count": len(self.nodes),
                    "edge_count": len(self.edges),
                    "source": "relay_cognition(v1.3 节点自组织)",
                },
                "nodes": list(self.nodes.values()),
                "edges": list(self.edges.values()),
            }
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                if pretty:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                else:
                    json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            try:
                self._mtime_ns = os.stat(path).st_mtime_ns
            except OSError:
                pass
            return path
        finally:
            _release_save_lock(lock)

    def _calibrate_relay_gap(self):
        """
        relay_gap="auto"：按全图边长分布取分位数当"差距过大"的门槛。

        为什么要有这个：写死 relay_gap=2.5 时，图里如果没有超过 2.5 的边，
        "直连过长 → 长中继器"这条触发路径就永远没有素材（实测活图最长边 1.286）。
        改成相对量后，门槛随图自己的尺度走；relay_retire 按固定比例跟着缩放，
        保持原来 2.5 → 1.25 的设计比例不变。
        """
        if self.relay_gap != "auto":
            return None
        lengths = sorted(e["length"] for e in self.edges.values()
                         if isinstance(e.get("length"), (int, float)))
        if not lengths:
            self.relay_gap = 2.5
        else:
            idx = min(len(lengths) - 1,
                      int(round(self.relay_gap_percentile * (len(lengths) - 1))))
            self.relay_gap = round(max(lengths[idx], self.relay_gap_floor), 3)
        self.relay_retire = round(self.relay_gap * self.relay_retire_ratio, 3)
        return {"edges": len(lengths), "percentile": self.relay_gap_percentile,
                "relay_gap": self.relay_gap, "relay_retire": self.relay_retire}

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"[warn] 读取失败({e})，以空图启动")
            return
        try:
            self._mtime_ns = os.stat(self.path).st_mtime_ns
        except OSError:
            self._mtime_ns = None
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
            # 2026-10-18：把"路过"（hits）和"真的帮上忙"（successes/misses）分开。
            # hits 是扩散时经过的次数；successes 只在中转成功/说话被接住时 +1。
            e.setdefault("successes", 0)
            e.setdefault("misses", 0)
            self.edges[e["id"]] = e
        self.rebuild_index()

    # ================= 邻接索引 =================
    # v2.2 性能修复：neighbors() / get_edge() 原来是"每次遍历全部边"，
    # 一轮跑 22972 次调用 × 30500 条边 = 7 亿次比较 → 光这两个函数就吃掉 202s（占整轮 86%）。
    # 改成加载时建一次索引，之后 O(度数)。
    def _pair_key(self, a, b):
        return (a, b) if a <= b else (b, a)

    def _index_edge(self, eid, e):
        a, b = e.get("source_id"), e.get("target_id")
        if a is None or b is None:
            return
        self._adj.setdefault(a, []).append((b, eid))
        self._adj.setdefault(b, []).append((a, eid))
        self._pair[self._pair_key(a, b)] = eid

    def _unindex_edge(self, eid, e):
        a, b = e.get("source_id"), e.get("target_id")
        for x in (a, b):
            lst = self._adj.get(x)
            if lst:
                self._adj[x] = [(o, i) for o, i in lst if i != eid]
        self._pair.pop(self._pair_key(a, b), None)

    def rebuild_index(self):
        """重建邻接索引（加载后 / 外部直接改过 edges 之后调用）。"""
        self._adj, self._pair = {}, {}
        for eid, e in self.edges.items():
            self._index_edge(eid, e)
        return self

    def remove_edge(self, eid):
        """删边（连带维护索引）。外部要删边请走这里，别直接 pop self.edges。"""
        e = self.edges.pop(eid, None)
        if e is not None:
            self._unindex_edge(eid, e)
        return e

    # ================= 基础查询 =================
    def get_edge(self, a, b):
        eid = self._pair.get(self._pair_key(a, b))
        return self.edges.get(eid) if eid else None

    def neighbors(self, nid):
        out = []
        for other, eid in self._adj.get(nid, ()):
            e = self.edges.get(eid)
            if e is not None:
                out.append((other, e))
        return out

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
            "hits": 0, "successes": 0, "misses": 0, "created_at": now_ts(),
        }
        self.edges[eid] = edge
        self._index_edge(eid, edge)
        return eid

    def delete_node(self, nid):
        if nid not in self.nodes:
            return False
        for _other, eid in list(self._adj.get(nid, ())):   # 靠索引删边，不再扫全图
            self.remove_edge(eid)
        self._adj.pop(nid, None)
        del self.nodes[nid]
        return True

    # ================= ① 节点自发响应 =================
    def _pool_stats(self, pool, stimulus=""):
        """响应池体检：这个词是"真有经验"，还是只在概念表里见过。

        判据（v2.4.1，按副本实测修正）：**绝对条数**，不是占比。
        原因：吉他池子 317 个节点里 313 个是预训练概念（"吉他评测办公室"这种），
        注入 4 条亲身经历后占比只有 0.013，按 0.2 的占比判据要攒 **64 条**才翻档——
        "有没有亲身经历"是计数问题，概念表节点不该进分母。
        经验 = source ∈ gap_sources（默认 对话 + 检索）。
        注意别用 usage_count：大扩散会把它灌到 4.9，分不出来。
        """
        if not pool:
            return {"size": 0, "experience": 0, "conv_ratio": 0.0,
                    "state": "new", "stimulus": stimulus}
        n = len(pool)
        exp = sum(1 for i in pool if self.nodes.get(i, {}).get("source") in self.gap_sources)
        return {"size": n, "experience": exp, "conv_ratio": round(exp / n, 3),
                "state": "known" if exp >= self.min_experience else "gap",
                "stimulus": stimulus}

    def node_text(self, nid):
        """节点的感受野文本（tags+name+content）——眼睛打分与 IDF 拟合共用同一份。"""
        n = self.nodes[nid]
        return "".join(n.get("tags", [])) + n["name"] + n.get("content", "")

    def fit_eye(self, verbose=True):
        """用图里所有内容节点的感受野文本拟合眼睛（idf 模式需要，其它模式空转）。"""
        if getattr(self.eye, "mode", "char") != "idf":
            return self.eye
        t0 = time.time()
        texts = [self.node_text(nid) for nid in self.content_nodes()]
        self.eye.fit(texts)
        if verbose:
            print(f"[眼睛] idf：用 {len(texts)} 个节点文本拟合完成"
                  f"（{time.time() - t0:.1f}s，词表 {len(getattr(self.eye, '_idf', {}))} 条）")
        return self.eye

    def node_response(self, nid, stimulus):
        """
        每个节点按自己的感受野(tags+name+content)判断刺激跟自己有关吗。
        返回响应强度 0~1。语义：节点自己放电，不是外部打分。

        v2.0 升级：感受野的"尺子"从写死的字符重合率换成可插拔的
        SemanticEye —— char 模式行为与 v1.x 完全一致；vector 模式
        按向量语义距离度量，认得同义词（"直播"能点着"开播"节点）。
        """
        n = self.nodes[nid]
        if self.is_relay(nid):
            return 0.0
        text = self.node_text(nid)
        if not stimulus:
            return 0.0
        raw = self.eye.measure(stimulus, text)
        score = min(1.0, raw + n.get("importance", 0.0) * self.response_bonus)
        if n.get("status") == "dormant":
            # 休眠 ≠ 死：打折仍能响应（待唤醒），够强的刺激会把它叫回来
            # —— 对应设计里"断开不等于删除，场景再现时临时增强"那一句
            score *= self.dormant_wake_factor
        return score

    def respond_pool(self, stimulus):
        """输入刺激 → 所有节点自发响应，超阈值的全部被点燃（不钦点种子）"""
        pool = {}
        for nid in self.content_nodes():
            score = self.node_response(nid, stimulus)   # v2.1：只算一次（原来推导式 + if 算了两遍）
            if score >= self.response_threshold:
                pool[nid] = score
        return pool

    # ================= ② 激活扩散（边=弹簧） =================
    def spread(self, pool, record=True):
        """
        从点火池扩散：能量沿边传播，每过一条边乘衰减(边长决定)。
        多个信号汇聚时加权求和。低于激活阈值的不响应。
        返回 energy(所有收到能量的节点), log

        spread_norm_beta（§54 饱和治理，默认 0 = 老行为）：
            每个节点把能量分给它所有出边时，先除以 deg^β。β=0 是老行为（枢纽一喊全场，
            能量多路相加到 233，半张图过阈值）；β=1 是能量守恒（每个节点把 e 均分给出边）。
            实测 β=0.25：r(能量,度数) 从 0.874 掉到 0.011，激活面 27,245 → 45。

        record=False：只算不记（不 +hits）。reception 的判断走这条，判断只该看不该记。
        """
        energy = {nid: r for nid, r in pool.items()}
        fired = set()
        queue = deque([(nid, e) for nid, e in energy.items()])
        log = []
        # P3（2026-10-18）：热路径内联 neighbors()/_attenuation()。
        # 实测 spread 2.8s 里有 1.0s 花在 8 万次 neighbors() 调用、0.37s 在 20 万次
        # _attenuation() 调用上；两者都是纯查表，没必要每边一次函数调用。
        _adj = self._adj
        _edges = self.edges
        _lam = self.lam
        _exp = math.exp
        _thr = self.activation_threshold
        _LOG_CAP = 1000       # log 只是调试窗；大图上 20 万条 f-string 要 0.5s
        _beta = float(getattr(self, "spread_norm_beta", 0.0) or 0.0)
        while queue:
            nid, e = queue.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            nbs = _adj.get(nid, ())
            if _beta and nbs:
                share = e / (len(nbs) ** _beta)     # 均分给出边：枢纽不再一喊全场
            else:
                share = e
            for nb, eid in nbs:
                edge = _edges.get(eid)
                if edge is None:
                    continue
                send = share * _exp(-_lam * edge["length"])
                if send < _thr:
                    continue
                energy[nb] = energy.get(nb, 0.0) + send
                if record:
                    edge["hits"] += 1
                if len(log) < _LOG_CAP:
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
                edge["successes"] = int(edge.get("successes", 0)) + 1
                self.events.append(
                    f"  [中继-强化] {relay_id[:8]} 中转成功(第{r['relay_hits']}次)，"
                    f"中间值→{r['relay_value']}，两端直连边长→{edge['length']}")
            elif r["relay_hits"] >= self.relay_hits_to_bridge:
                new_len = round(self.relay_gap * self.bridge_factor, 3)
                bridge = self.add_edge(a, b, length=new_len)
                be = self.edges.get(bridge) if bridge else None
                if be is not None:
                    be["successes"] = int(be.get("successes", 0)) + 1
                self.events.append(
                    f"  [中继-成桥] {relay_id[:8]} 中转满{r['relay_hits']}次，"
                    f"两端建立直连边(长{new_len})——桥把路修通了")
        else:
            r["relay_value"] = round(max(r.get("relay_value", 0.0) - self.relay_penalty, 0.0), 3)
            edge = self.get_edge(a, b) if a and b else None
            if edge:
                edge["misses"] = int(edge.get("misses", 0)) + 1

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
            if not n or n.get("type") == "relay" or n.get("status") == "dormant":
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

    # ================= ⑥ 激活补强 & 回声识别 =================
    def is_echo(self, nid):
        """复述回声：用户整句原话被 feed 长成的节点，不算记忆。
        只有长句（>6字）才算回声；短词（如「烘焙」）是真实记忆，放行。"""
        n = self.nodes.get(nid, {})
        if n.get("source") != "输入刺激":
            return False
        name = n.get("name") or n.get("title") or nid
        return len(name) > 6

    def enrich(self, text, act):
        """feed 对整句新话题首次不激活：用节点名/标签子串匹配补点亮。

        返回合并后的 act。只点亮真正的记忆（跳过回声节点）。
        """
        hits = {}
        for nid, n in self.nodes.items():
            if self.is_echo(nid):
                continue
            name = n.get("name") or n.get("title") or nid
            for kw in [name] + (n.get("tags") or []):
                if len(kw) >= 2 and kw in text:
                    hits[nid] = hits.get(nid, 0) + 1.0
        if not hits:
            return act
        if act:
            merged = dict(act)
            for nid, w in hits.items():
                merged[nid] = max(merged.get(nid, 0), 0.6 * w)
            return merged
        return {nid: 0.8 * w for nid, w in hits.items()}

    # ================= 主入口 =================
    def feed(self, stimulus, tags=None, learn=True, grow=True):
        """
        喂一条输入刺激，走完整条链路：
        响应 → 扩散 → 中继生长/学习/退役 → 新概念入网（可关） → 聚合反应
        返回 (reply, activated, log, pool)

        grow=False：只做「读」——响应/扩散/激活，不隐式生长记忆节点。
        记忆写入交给上层显式 add_node/add_memory，避免双写。
        """
        self.events = [f"[输入] 「{stimulus}」"]
        self._tick += 1
        self.last_energy = {}
        self.last_pool = {}
        pool = self.respond_pool(stimulus)
        self.last_pool = pool

        # 三档信号（v2.4）：光看"有没有响应"太粗，实测半张图（8260 个预训练概念）
        # 都是"认得这个词、但一次都没被生活碰过"——响应池里"对话来源"占比 ≈ 0。
        # 这一档不建节点、也不说话，只记一个缺口信号，交给上层攒够次数再处理。
        self.last_pool_stats = self._pool_stats(pool, stimulus)
        if self.last_pool_stats["state"] == "gap":
            self.events.append(
                f"  [缺口] 「{stimulus}」有词无经验（对话来源占比 "
                f"{self.last_pool_stats['conv_ratio']}、池子 {self.last_pool_stats['size']}）"
                f" → 该长新经验了")

        if not pool:
            if grow:
                self._new_concept(stimulus, tags)
            reply = self._compose(stimulus, {})
            activated = {}
            log = []
        else:
            energy, log = self.spread(pool)
            self.last_energy = energy          # 接住判断（reception）直接复用，不再重算一遍
            activated = {k: v for k, v in energy.items()
                         if v >= self.activation_threshold}
            # 1) 差距过大 → 长中继器（grow=False 时不该隐式生长，按 docstring 跳过）
            if grow:
                self._grow_relay_if_needed(pool)
            # 2) 借道学习：本轮收到能量的中继器按成败修正中间值
            for nid, e in energy.items():
                n = self.nodes.get(nid)
                if n and n.get("type") == "relay":
                    self._relay_learn(nid, success=e >= self.activation_threshold)
            # 3) 生命周期检查：功成身退 / 闲置衰老
            self._check_relay_lifecycle()
            # 4) 记录使用（复习）+ 重要性成长 + 唤醒休眠节点
            ts = now_ts()          # P3：一次循环只取一次时间（原来 38,493 次 strftime）
            for nid in activated:
                n = self.nodes.get(nid)
                if n and n.get("type") != "relay":
                    if n.get("status") == "dormant":
                        n["status"] = "active"
                        n.pop("dormant_since", None)
                        self.events.append(
                            f"  [复活] [{n['name'][:8]}] 被刺激唤醒，重新进入响应池")
                    n["usage_count"] += 1
                    n["last_active"] = ts
                    n["importance"] = round(min(1.0, n.get("importance", 0.1) + self.importance_growth), 3)
            reply = self._compose(stimulus, activated)
        if learn and not self.defer_save:
            # 存盘策略（v2.3）：默认 learn=True 就落盘（旧行为不变）。
            # 一轮里除了 feed 还要做别的事、之后自己会统一存盘的调用方（run_v21.run_round）
            # 可以把 g.defer_save=True，避免一轮把 13 MiB 全图白白写两遍。
            self.save()
        return reply, activated, log, pool


# ================= 演示 =================
if __name__ == "__main__":
    print("自适应认知机制 v1.3 · 节点自组织引擎（模块自检）")
    g = RelayCognition("demo_v13_graph.json")
    print(f"节点 {len(g.nodes)} 个，边 {len(g.edges)} 条")
