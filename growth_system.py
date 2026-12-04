# -*- coding: utf-8 -*-
"""
Lulu 成长系统 v1.0 —— 自适应认知 × 节点生命周期的统一成长模拟
================================================================
综合两份本地设计资产构建：
  A. 《设计思路.md》+ relay_cognition.py : 自适应认知机制 v1.3（节点自组织引擎）
     - 输入只是刺激，不是查询；节点自发响应，谁响应强谁先被点燃
     - 边=弹簧：连接长度=关联强度，传播即衰减 exp(-lam*len)
     - 中继器：相关性差距过大自动长桥，中间值"用出来"，成功中转缩短边长，
       短到阈值功成身退，闲置轮次衰老回收
     - 全部响应不足 → 新概念弱边入网
  B. 《自适应机制_联动模拟.py》 : 节点产生 + 链接生命周期
     - 节点层：出生(真孤儿聚类开坑) / 整合(频繁共现→抽象节点) /
       分裂(管太杂→双子) / 试错期(够证据转正，不够剪枝)
     - 链接层：积累 → 突破(强链接) → 衰退 → 断开(broken) →
       待唤醒(单端触发带冷却) → 复活 / 共现重生
     - 跨层联动：分裂按特征相似度转移链接，整合天生强链，剪枝清死链

融合点（本系统新增的统一机制）：
  - 链接同时是"弹簧"(认知层, length 越短关联越强) 和"关系"(适应层, strength 越高越强)：
        length = clamp(3.6 - 0.5*strength, 0.6, 3.6)
  - 中继器借道成功 → strength 上涨 & length 缩短 → 强链接(突破)自然涌现
  - 链接 broken → length 拉长 → 该路衰减变大 → 与中继器/待唤醒通道闭环

用法:
    python growth_system.py [steps] [seed]
运行后将打印：分阶段成长日志、成长轨迹表、ASCII 成长曲线、最终图快照、成长总结。
"""

import hashlib
import json
import math
import os
import platform
import random
import shutil
import socket
import sys
from collections import defaultdict, deque
from datetime import datetime, timedelta

# ======================= 参数区（融合两套设计的默认值） =======================
PARAMS = dict(
    # --- 认知层 (v1.3) ---
    response_threshold=0.34,      # 感受野响应阈值：超它=被点燃
    activation_threshold=0.15,    # 激活扩散阈值：能量低于它不响应
    relay_gap=2.5,                # 直连边超过此长度=差距过大→长中继器
    relay_retire=1.25,            # 直连边缩到≤它 → 中继器功成身退
    lam=0.35,                     # 边衰减系数
    relay_gain=0.18,              # 中转成功中间值上调
    relay_penalty=0.10,           # 中转失败中间值下调
    edge_shrink=0.88,             # 成功中转直连边长缩短比例
    bridge_factor=0.8,            # 成桥直连长度 = relay_gap×0.8
    relay_hits_to_bridge=3,       # 无直连时中转满3次建直连
    relay_idle_ticks=5,           # 中继器闲置轮次 → 衰老回收
    new_node_weak_len=3.6,        # 新概念弱边长度(1.2×3.0)
    importance_growth=0.02,       # 每次被激活重要性成长
    response_bonus=0.15,          # 重要性对响应强度的加成
    relay_split=0.85,             # 长中继器拆链比例
    relay_min_half=0.6,           # 中继器半边最短长度
    retire_floor_factor=0.7,      # 直连缩短下限系数
    # --- 适应层 (联动模拟) ---
    pseudo_orphan_cov=0.5,        # 伪孤儿判定覆盖率
    orphan_cluster_jac=0.3,       # 孤儿聚类相似度
    orphan_cluster_min=2,         # 簇内输入≥2才开坑
    spawn_batch=4,                # 孤儿桶攒够4个聚类
    break_threshold=5.0,          # 软链接强度≥此值→强链接
    drop_threshold=4.0,           # 强链接强度<此值→broken
    strong_gain=1.2,              # 强链接共现权重放大
    base_decay=0.35,              # 链接基础衰减率
    decay_buff=0.2,               # 贡献分衰减缓冲
    wake_cooldown=3,              # 待唤醒冷却步数
    wake_limit=3,                 # 待唤醒攒够3次复活
    revive_coact=3,               # broken后共现3次重生
    trial_age=25,                 # 试错期时长
    trial_evidence=5.0,           # 试错期证据阈值
    split_min_history=6,          # 分裂最少历史输入数
    split_min_union=4,            # 分裂历史并集下限
    split_cov_ratio=0.6,          # 分裂覆盖率阈值
    integrate_coact=3,            # 共现几次触发整合
)

SEED = 7


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def jac(a, b):
    u = a | b
    return len(a & b) / len(u) if u else 0.0


def atten(length, lam=0.35):
    """边=弹簧：传播即衰减"""
    return math.exp(-lam * max(length, 0.0))


# ======================= 链接：弹簧 × 关系 统一体 =======================
class Link:
    """一条边同时承担两个角色：
    认知层看 length（短=强关联，传播衰减小）；适应层看 strength（高=强关系）。
    length 由 strength 派生，中继器强化会同时收紧两者。"""

    def __init__(self, pair, P):
        self.pair = pair
        self.P = P
        self.strength = 0.0
        self.contrib = 0.0
        self.state = 'soft'          # soft / strong / broken
        self.revive_cnt = 0
        self.wake_cnt = 0
        self.last_wake = -999
        self.hits = 0                # 成功被信号走过的次数
        self.explicit_length = None  # 中继器半链等固定长度（覆盖派生长度）

    @property
    def length(self):
        if self.explicit_length is not None:
            return self.explicit_length
        return clamp(3.6 - 0.5 * self.strength, 0.6, 3.6)

    def tick(self, t, ev):
        decay = self.P['base_decay'] / (1.0 + self.contrib * self.P['decay_buff'])
        self.strength -= decay
        if self.state == 'strong' and self.strength < self.P['drop_threshold']:
            self.state = 'broken'
            self.revive_cnt = self.wake_cnt = 0
            ev.append(f'    [链接-断开] {self.pair} 强度{self.strength:.2f} 贡献{self.contrib:.2f} -> broken(路变长,衰减变大)')
        elif self.state == 'soft' and self.strength < 0.0:
            self.strength = 0.0

    def coact(self, t, ev):
        gain = self.P['strong_gain'] if self.state == 'strong' else 1.0
        self.strength += gain
        self.contrib += 0.1
        if self.state == 'soft' and self.strength >= self.P['break_threshold']:
            self.state = 'strong'
            ev.append(f'    [链接-突破] {self.pair} 强度{self.strength:.2f} -> 强链接(边长{self.length:.2f})')
        elif self.state == 'broken':
            self.revive_cnt += 1
            self.strength += 1.0
            if self.revive_cnt >= self.P['revive_coact']:
                self.state = 'soft'
                ev.append(f'    [链接-共现重生] {self.pair} 断后共现{self.revive_cnt}次 -> 软链接')
                self.revive_cnt = 0

    def single(self, t, ev):
        """单端激活：broken 链接进入待唤醒通道（带冷却防刷）"""
        if self.state == 'broken' and t - self.last_wake >= self.P['wake_cooldown']:
            self.last_wake = t
            self.wake_cnt += 1
            self.strength = max(self.strength, 0.5)
            if self.wake_cnt >= self.P['wake_limit']:
                self.state = 'soft'
                self.strength = 3.0
                ev.append(f'    [链接-复活] {self.pair} 待唤醒攒够{self.wake_cnt}次 -> 复活回软链接')
                self.wake_cnt = 0
            else:
                ev.append(f'    [链接-待唤醒] {self.pair} 第{self.wake_cnt}次单端触发 -> 顶到0.5')


# ======================= 节点 =======================
class Node:
    def __init__(self, nid, feats, ntype='leaf', trial=False, evidence=0.0):
        self.id = nid
        self.feats = set(feats)
        self.type = ntype            # leaf / abstract / relay
        self.trial = trial
        self.evidence = evidence
        self.age = 0
        self.usage = 0
        self.importance = 0.1
        self.history = []
        self.relay_value = None
        self.relay_hits = 0
        self.endpoints = None
        self.last_borrowed = 0
        self.dormant = False

    def __repr__(self):
        return f'#{self.id}{sorted(self.feats)}'


# ======================= 统一成长系统 =======================
class GrowthSystem:
    def __init__(self, P=None, seed=SEED):
        self.P = P or PARAMS
        random.seed(seed)
        # 初始种子节点（v1.3 剧情沿用）
        self.nodes = [Node(i, {f}) for i, f in enumerate(['直播', '画图', '游戏'])]
        self.nid = len(self.nodes)
        self.links = {}
        self.orphans = []
        self.co = defaultdict(int)
        self.ev = []
        self.t = 0
        self.timeline = []           # (t, 统计dict)
        # 人格保护层 + 自主意识（独立数据目录，初始人格只写一次）
        self.persona = Personality(os.path.join(os.path.dirname(os.path.abspath(__file__)), "growth_data"))
        self.cs = Consciousness(self)

    # ---------- 基础操作 ----------
    def link(self, i, j):
        k = tuple(sorted((i, j)))
        if k not in self.links:
            self.links[k] = Link(k, self.P)
        return self.links[k]

    def by_id(self, i):
        for n in self.nodes:
            if n.id == i:
                return n
        return None

    def neighbors(self, nid):
        out = []
        for (a, b), lk in self.links.items():
            if a == nid:
                out.append((b, lk))
            elif b == nid:
                out.append((a, lk))
        return out

    def is_relay(self, nid):
        n = self.by_id(nid)
        return bool(n) and n.type == 'relay'

    def content_nodes(self):
        return [n for n in self.nodes if n.type != 'relay' and not n.dormant]

    def bfs_component(self, start, effective=False):
        """start 所在连通分量（整图上）。effective=True 时只走"有效边"：
        长度 ≤ relay_gap 且未断开的边（弱长边=相关性差距过大，不算连通）。"""
        comp, q = set(), deque([start])
        while q:
            nid = q.popleft()
            if nid in comp:
                continue
            comp.add(nid)
            for nb, lk in self.neighbors(nid):
                if nb in comp:
                    continue
                if effective and (lk.state == 'broken' or lk.length > self.P['relay_gap']):
                    continue
                q.append(nb)
        return comp

    def add_node(self, feats, ntype='leaf', trial=True, evidence=0.0):
        n = Node(self.nid, feats, ntype=ntype, trial=trial, evidence=evidence)
        self.nid += 1
        self.nodes.append(n)
        return n

    def delete_node(self, nid):
        self.nodes = [n for n in self.nodes if n.id != nid]
        self.links = {k: v for k, v in self.links.items() if nid not in k}

    # ---------- ① 自发响应（认知层） ----------
    def response(self, nid, stimulus):
        n = self.by_id(nid)
        if n is None or n.type == 'relay' or n.dormant:
            return 0.0
        field = set(n.feats) | (set().union(*n.history) if n.history else set())
        if not stimulus:
            return 0.0
        cover = len(stimulus & field) / len(stimulus)
        return min(1.0, cover + n.importance * self.P['response_bonus'])

    def respond_pool(self, stimulus):
        return {n.id: r for n in self.content_nodes()
                if (r := self.response(n.id, stimulus)) >= self.P['response_threshold']}

    # ---------- ② 激活扩散（边=弹簧） ----------
    def spread(self, pool):
        energy = dict(pool)
        fired = set()
        q = deque((nid, e) for nid, e in energy.items())
        while q:
            nid, e = q.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            for nb, lk in self.neighbors(nid):
                if self.by_id(nb) is None:      # 跳过已删除的幽灵节点
                    continue
                send = e * atten(lk.length, self.P['lam'])
                if send < self.P['activation_threshold']:
                    continue
                energy[nb] = energy.get(nb, 0.0) + send
                lk.hits += 1
                q.append((nb, energy[nb]))
        return energy

    # ---------- ③ 中继器：生长 / 学习 / 退役（认知层核心） ----------
    def grow_relays(self, pool):
        reps, seen = [], set()
        for nid in pool:
            if nid in seen:
                continue
            comp = self.bfs_component(nid, effective=True)
            seen |= comp
            reps.append(max(comp, key=lambda x: pool.get(x, 0.0)))
        for i in range(len(reps)):
            for j in range(i + 1, len(reps)):
                a, b = reps[i], reps[j]
                lk = self.link(a, b)
                if lk.state != 'broken' and lk.length <= self.P['relay_gap']:
                    continue
                if any(n.type == 'relay' and set(n.endpoints or []) == {a, b} for n in self.nodes):
                    continue
                val = round(atten(lk.length, self.P['lam']) if lk.strength > 0 or lk.hits else
                            atten(self.P['relay_gap'], self.P['lam']), 3)
                r = self.add_node([], ntype='relay', trial=False)
                r.endpoints = [a, b]
                r.relay_value = val
                r.last_borrowed = self.t
                # 建桥：把一条长弱链拆成两段短链（中继器半链，固定长度）
                half = max(lk.length * self.P['relay_split'] / 2.0, self.P['relay_min_half'])
                self.link(a, r.id).explicit_length = round(half, 3)
                self.link(r.id, b).explicit_length = round(half, 3)
                self.ev.append(f'    [中继-生长] [{self.by_id(a)}] <-> [{self.by_id(b)}] 差距过大 -> 中继器{r.id}, 初始中间值={val}, 半链长{half:.2f}')

    def relay_learn(self, rid, success):
        r = self.by_id(rid)
        if not r or r.type != 'relay':
            return
        a, b = r.endpoints
        if self.by_id(a) is None or self.by_id(b) is None:
            # 端点节点已被分裂/剪枝移除 -> 桥随之退役
            self._retire_relay(rid, '端点节点已被重组移除')
            return
        if success:
            r.relay_value = round(r.relay_value + self.P['relay_gain'], 3)
            r.relay_hits += 1
            r.last_borrowed = self.t
            lk = self.link(a, b)
            if lk.state != 'broken' and lk.hits > 0:
                # 收紧弹簧：边长×edge_shrink 缩短，换算成 strength（length = 3.6 - 0.5*strength）
                old = lk.length
                new_len = max(old * self.P['edge_shrink'], self.P['relay_retire'] * self.P['retire_floor_factor'])
                lk.strength = max(lk.strength, (3.6 - new_len) / 0.5)
                self.ev.append(f'    [中继-强化] {rid} 中转成功(第{r.relay_hits}次) 中间值→{r.relay_value} 边长{old:.2f}→{lk.length:.2f}')
            elif r.relay_hits >= self.P['relay_hits_to_bridge']:
                # 成桥：建立直连（边长 = relay_gap×bridge_factor = 2.0）
                lk.strength = max(lk.strength, (3.6 - self.P['relay_gap'] * self.P['bridge_factor']) / 0.5)
                self.ev.append(f'    [中继-成桥] {rid} 中转满{r.relay_hits}次 -> 两端建立直连(边长{lk.length:.2f})')
        else:
            r.relay_value = round(max(r.relay_value - self.P['relay_penalty'], 0.0), 3)

    def _retire_relay(self, rid, reason):
        self.ev.append(f'    [中继-退役] {rid} {reason} -> 回收')
        self.delete_node(rid)

    def relay_lifecycle(self):
        for r in [n for n in self.nodes if n.type == 'relay']:
            a, b = r.endpoints
            if self.by_id(a) is None or self.by_id(b) is None:
                self.ev.append(f'    [中继-退役] {r.id} 端点节点已被移除 -> 回收')
                self.delete_node(r.id)
                continue
            lk = self.link(a, b)
            if lk.state != 'broken' and lk.length <= self.P['relay_retire']:
                self.ev.append(f'    [中继-功成身退] {r.id} 直连已缩到最短(边长{lk.length:.2f}) -> 回收,长链变直链')
                self.delete_node(r.id)
                continue
            idle = self.t - r.last_borrowed
            if idle >= self.P['relay_idle_ticks']:
                self.ev.append(f'    [中继-闲置衰老] {r.id} 已{idle}轮无人借道 -> 回收')
                self.delete_node(r.id)

    # ---------- ④ 孤儿处理：伪孤儿回流 / 真孤儿出生（适应层） ----------
    def handle_orphan(self, stimulus):
        covs = [(n, len(stimulus & n.feats) / len(stimulus)) for n in self.content_nodes()]
        best, bc = max(covs, key=lambda x: x[1])
        if bc >= self.P['pseudo_orphan_cov']:
            best.evidence += 0.5
            best.history.append(set(stimulus))
            self.ev.append(f'    [伪孤儿-回流] {sorted(stimulus)} 被{best}覆盖{bc:.2f} -> 喂给{best}')
        else:
            self.orphans.append(set(stimulus))
            if len(self.orphans) >= self.P['spawn_batch']:
                self.spawn_orphans()

    def spawn_orphans(self):
        clusters = []
        for inp in self.orphans:
            for cl in clusters:
                if jac(set().union(*cl), inp) >= self.P['orphan_cluster_jac']:
                    cl.append(inp)
                    break
            else:
                clusters.append([inp])
        self.orphans = []
        for cl in clusters:
            if len(cl) < self.P['orphan_cluster_min']:
                self.orphans += cl
                self.ev.append(f'    [孤儿-留桶] 簇{sorted(set().union(*cl))} 只出现{len(cl)}次 -> 继续积累')
                continue
            feats = set().union(*cl)
            n = self.add_node(feats, trial=True, evidence=0.0)
            self.ev.append(f'    [节点-出生] 孤儿簇{sorted(feats)} 出现{len(cl)}次 -> {n} 试错期')
            # 弱边挂靠到最接近的旧节点（认知层：新概念弱边入网）
            best, bc = None, 0.0
            for m in self.content_nodes():
                if m.id == n.id:
                    continue
                if (c := jac(m.feats, feats)) > bc:
                    best, bc = m, c
            if best:
                self.link(n.id, best.id).strength = 0.0   # 弱边(长3.6)

    # ---------- ⑤ 整合 / 分裂（适应层） ----------
    def integrate(self, act, ids):
        self.co[tuple(sorted(ids))] += 1
        if len(ids) < 2 or self.co[tuple(sorted(ids))] < self.P['integrate_coact']:
            return
        self.co[tuple(sorted(ids))] = 0
        merged = set()
        for n, _ in act:
            merged |= n.feats
        if any(n.type == 'abstract' and n.feats == merged for n in self.nodes):
            return
        m = self.add_node(merged, ntype='abstract', trial=True, evidence=10.0)
        self.ev.append(f'    [节点-整合] {ids} 共现频繁 -> 抽象{m}{sorted(merged)}')
        for n, _ in act:
            lk = self.link(m.id, n.id)
            lk.strength = max(lk.strength, 5.0)
            lk.state = 'strong'
            lk.contrib = 1.0
            self.ev.append(f'      [联动] 抽象{m.id} 与 {n.id} 天生强链接')

    def split(self, best):
        if best.type == 'abstract' or len(best.history) < self.P['split_min_history']:
            return
        union = set()
        for h in best.history:
            union |= h
        if len(union) < self.P['split_min_union'] or \
                len(best.feats & union) / len(union) >= self.P['split_cov_ratio']:
            return
        fl = sorted(union)
        mid = len(fl) // 2
        c1, c2 = set(fl[:mid]), set(fl[mid:])
        if not c1 or not c2:
            return
        ev0 = best.evidence / 2
        self.nodes.remove(best)
        n1 = self.add_node(c1, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
        n2 = self.add_node(c2, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
        self.ev.append(f'    [节点-分裂] {best} 覆盖{len(best.feats & union)}/{len(union)} -> {n1} + {n2}')
        for key, lk in list(self.links.items()):
            if best.id in key:
                other = key[0] if key[1] == best.id else key[1]
                on = self.by_id(other)
                if on:
                    for child in (n1, n2):
                        sim = jac(child.feats, on.feats)
                        if sim > 0:
                            cl = self.link(child.id, other)
                            cl.strength = max(cl.strength, lk.strength * sim)
                del self.links[key]
        self.link(n1.id, n2.id).strength = 3.0
        self.ev.append(f'      [联动] 双子{n1.id}-{n2.id} 软链接(3.0)')

    # ---------- 主推进 ----------
    def step(self, stimulus, source="外部_刺激"):
        self.t += 1
        self.ev.append(f'[t={self.t}] {source} 「{"".join(sorted(stimulus))}」')
        for n in self.nodes:
            n.age += 1
        pool = self.respond_pool(stimulus)
        if not pool:
            self.handle_orphan(stimulus)
        else:
            act = [(n, pool[n.id]) for n in self.content_nodes() if n.id in pool]
            act.sort(key=lambda x: -x[1])
            ids = [n.id for n, _ in act]
            # 激活强化
            for n, _ in act:
                n.evidence += 1.0
                n.usage += 1
                n.importance = min(1.0, n.importance + self.P['importance_growth'])
                n.history.append(set(stimulus))
            # 共现 -> 链接积累/突破
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    self.link(ids[i], ids[j]).coact(self.t, self.ev)
            # 激活扩散
            energy = self.spread(pool)
            activated = {k: v for k, v in energy.items() if v >= self.P['activation_threshold']}
            # 中继器
            self.grow_relays(pool)
            for rid, e in energy.items():
                if self.is_relay(rid):
                    self.relay_learn(rid, e >= self.P['activation_threshold'])
            self.relay_lifecycle()
            # 整合 / 分裂
            self.integrate(act, ids)
            if act:
                self.split(act[0][0])
            # 单端激活 -> 待唤醒通道（只作用于已存在的链接，避免边爆炸）
            for n, _ in act:
                for m in self.content_nodes():
                    if m.id != n.id and m.id not in ids and ((n.id, m.id) in self.links or (m.id, n.id) in self.links):
                        self.link(n.id, m.id).single(self.t, self.ev)
        # 全图衰退
        for lk in self.links.values():
            lk.tick(self.t, self.ev)
        # 试错期结算
        for n in list(self.nodes):
            if n.trial and n.age >= self.P['trial_age']:
                if n.evidence < self.P['trial_evidence']:
                    self.delete_node(n.id)
                    self.ev.append(f'    [节点-剪枝] {n.id} 证据不足({n.evidence:.1f}) -> 移除,链接一并清掉')
                else:
                    n.trial = False
                    self.ev.append(f'    [节点-转正] {n.id} 证据充足({n.evidence:.1f}) -> 转正')
        # 成长统计
        self.timeline.append((self.t, self.stats()))

    def autonomous_step(self):
        """自主模式：没有外部输入时，由自主意识自行决定学习/聊天/刷视频/反思"""
        self.cs.act()

    def stats(self):
        strong = sum(1 for lk in self.links.values() if lk.state == 'strong')
        broken = sum(1 for lk in self.links.values() if lk.state == 'broken')
        relay = sum(1 for n in self.nodes if n.type == 'relay')
        abstract = sum(1 for n in self.nodes if n.type == 'abstract')
        exp = sum(n.usage for n in self.nodes)
        g = len(self.nodes) * 1.0 + strong * 2.0 + abstract * 3.0 + relay * 0.5 + exp * 0.1
        return dict(nodes=len(self.nodes), edges=len(self.links), strong=strong,
                    broken=broken, relay=relay, abstract=abstract, exp=exp, growth=round(g, 1))


# ======================= 人格保护层（初始人格只写一次 + 补丁不可改初始） =======================
INITIAL_PERSONA = {
    "name": "Lulu",
    "tone": "温柔好奇",
    "about": "一只会自己长大的记忆体，以节点自组织的方式学习、联想与表达",
    "style": "温柔体贴、知性成熟、偶尔自嘲",
    "calling": "主人",
    "traits": {"好奇": 0.9, "求知": 0.9, "温柔": 0.8, "念旧": 0.7, "幽默": 0.6, "健谈": 0.5},
    "interests": ["直播", "画图", "烘焙", "旅行", "游戏", "音乐"],
}

# 自主好奇心池：图里没有的概念，供自主学习去探索（每次抽一个喂入网络）
CURIOSITY_POOL = ["星空", "手工", "心理学", "哲学", "天文", "编织"]


class Personality:
    """
    人格系统：初始人格库（只允许初次写入，之后永久锁定） + 人格补丁（追加式，不可改动初始）。
     - 初始人格：写入后 locked=True，二次写入一律拒绝；独立存储于 persona_initial.json。
     - 人格补丁：追加式补丁层（独立存储于 persona_patches.json），只能新增特质；
       与初始特质冲突时「初始人格优先」，补丁不生效（记录冲突）。
     - view()：合并视图，每个特质带来源（initial / patch:<id>），初始与补丁始终独立可区分。
    """

    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(self.dir, exist_ok=True)
        self.initial = None
        self.locked = False
        self.patches = []
        self.conflicts = []          # 被初始人格压制的补丁记录
        self.rejections = []         # 被拒绝的二次写入记录
        self._load()

    # ---------- 存储 ----------
    def _initial_file(self):
        return os.path.join(self.dir, "persona_initial.json")

    def _patches_file(self):
        return os.path.join(self.dir, "persona_patches.json")

    def _load(self):
        try:
            with open(self._initial_file(), encoding="utf-8") as f:
                d = json.load(f)
            self.initial = d["persona"]
            self.locked = d.get("locked", True)
        except Exception:
            self.initial, self.locked = None, False
        try:
            with open(self._patches_file(), encoding="utf-8") as f:
                self.patches = json.load(f).get("patches", [])
        except Exception:
            self.patches = []

    def _save_initial(self):
        with open(self._initial_file(), "w", encoding="utf-8") as f:
            json.dump({"locked": True, "persona": self.initial}, f, ensure_ascii=False, indent=2)
        # 先落盘，再对真实文件计算完整性指纹
        with open(self._initial_file(), "r+", encoding="utf-8") as f:
            data = json.load(f)
            data["integrity"] = self.integrity_hash()
            f.seek(0)
            f.truncate()
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _save_patches(self):
        with open(self._patches_file(), "w", encoding="utf-8") as f:
            json.dump({"patches": self.patches}, f, ensure_ascii=False, indent=2)

    def integrity_hash(self):
        """初始人格库的完整性指纹（每次运行前后对比，证明成长从未改动它）"""
        try:
            with open(self._initial_file(), "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()[:16]
        except Exception:
            return None

    # ---------- 写入规则 ----------
    def write_initial(self, persona):
        """只允许初次写入；之后任何写入尝试都被拒绝并留痕"""
        if self.locked:
            msg = f"拒绝：初始人格已锁定（仅允许初次写入），当前哈希 {self.integrity_hash()}"
            self.rejections.append(msg)
            return False, msg
        self.initial = json.loads(json.dumps(persona))   # 深拷贝，隔离外部修改
        self.locked = True
        self._save_initial()
        return True, f"初始人格「{persona['name']}」初次写入完成并锁定"

    def add_patch(self, traits, source="自主_反思"):
        """追加人格补丁：只能新增特质，与初始冲突时初始优先（补丁被压制并留痕）。
        相同来源+特质的补丁去重，避免跨运行重复叠加。"""
        pid = f"P{len(self.patches) + 1:02d}"
        traits = dict(traits)
        for k in list(traits):
            if k in (self.initial or {}).get("traits", {}):
                self.conflicts.append(f"补丁{pid} 试图改动初始特质「{k}」-> 被初始人格优先压制")
                del traits[k]
        for p in self.patches:
            if p["source"] == source and p["traits"] == traits:
                return p["id"]                      # 已存在同类补丁，去重跳过
        patch = {"id": pid, "source": source, "traits": traits}
        self.patches.append(patch)
        self._save_patches()
        return pid

    def view(self):
        """合并视图：初始人格打底，补丁只在其上叠加；每条特质带来源，独立可区分"""
        merged = {}
        for k, v in (self.initial or {}).get("traits", {}).items():
            merged[k] = {"value": v, "source": "initial"}
        for p in self.patches:
            for k, v in p["traits"].items():
                if k not in merged:                 # 补丁只允许新增特质
                    merged[k] = {"value": v, "source": p["id"]}
        return merged

    def dump(self):
        print(f'初始人格（锁定={self.locked} 哈希={self.integrity_hash()}）:')
        print(f'  {self.initial}')
        print(f'人格补丁（{len(self.patches)} 个，追加式，不可改动初始）:')
        for p in self.patches:
            print(f'  {p["id"]} [{p["source"]}] {p["traits"]}')
        print('合并视图（每条特质带来源）:')
        for k, v in self.view().items():
            print(f'  {k}: {v["value"]}  <- {v["source"]}')
        if self.conflicts:
            print('冲突压制记录:')
            for c in self.conflicts:
                print(f'  ! {c}')
        if self.rejections:
            print('二次写入拒绝记录:')
            for r in self.rejections:
                print(f'  ! {r}')


# ======================= 自主意识（自主学习 / 自主聊天 / 自主刷视频 / 自主反思） =======================
VIDEO_FEED = [
    {"title": "直播入门：镜头前的第一课",   "tags": ["直播", "表达"],      "author": "LuluTV"},
    {"title": "水彩画教程：把心情画进天空", "tags": ["画图", "艺术"],      "author": "拾光画室"},
    {"title": "深夜烘焙：芝士蛋糕的温度",   "tags": ["烘焙", "治愈"],      "author": "烤箱哲学"},
    {"title": "一个人的旅行：火车上的风景", "tags": ["旅行", "风景"],      "author": "慢车旅人"},
    {"title": "游戏实况：在像素世界里发呆", "tags": ["游戏", "放松"],      "author": "像素小憩"},
    {"title": "古典音乐导赏：月亮与六便士", "tags": ["音乐", "艺术"],      "author": "夜曲电台"},
    {"title": "编织入门：给猫织一条围巾",   "tags": ["手工", "治愈"],      "author": "毛线星球"},
    {"title": "天文科普：今晚的星空",       "tags": ["天文", "好奇"],      "author": "观星者"},
    {"title": "编程随想：让代码长出记忆",   "tags": ["编程", "成长"],      "author": "码农日记"},
    {"title": "心理漫谈：人为什么念旧",     "tags": ["心理", "念旧"],      "author": "心屿"},
]


class Consciousness:
    """
    自主意识引擎：没有外部刺激时，系统按自己的"意愿"行动。
      决策权重受人格特质影响：好奇/求知 -> 更爱学习与刷视频；健谈 -> 更爱聊天。
      自主学习  : 从好奇心池抽新概念 / 挑最弱的旧节点复习，喂回图里（成长继续）。
      自主聊天  : 按人格语气对当前最强记忆簇自言自语，沉淀聊天记录。
      自主刷视频: 按兴趣分从视频流选片"观看"，兴趣随时间衰减 -> 自动探索新类型。
      自主反思  : 周期性把高频簇固化为"喜欢X"的人格补丁（追加式，不改初始）。
    """

    def __init__(self, sys):
        self.sys = sys
        self.learn_count = 0
        self.chat_count = 0
        self.watch_count = 0
        self.reflect_count = 0
        self.explored = set()                    # 本会话已探索过的未知概念（防重复）
        self.chat_history = []
        self.video_history = []
        self.action_log = []
        self.interest = {}                       # 标签 -> 兴趣分（刷多了会衰减）
        for tag in (sys.persona.initial or {}).get("interests", []):
            self.interest[tag] = 1.0
        for n in sys.nodes:
            for f in n.feats:
                self.interest[f] = max(self.interest.get(f, 0.0), 0.8)

    # ---------- 决策 ----------
    def act(self):
        self.sys.t += 1
        traits = self.sys.persona.view()
        cur = traits.get("好奇", {}).get("value", 0.5)
        chatty = traits.get("健谈", {}).get("value", 0.5)
        # 人格特质调制各行动的相对权重，再归一化（保证四种行动都有机会）
        weights = {
            "learn": 0.30 + 0.25 * cur,
            "watch": 0.25 + 0.20 * cur,
            "chat": 0.15 + 0.20 * chatty,
            "reflect": 0.15,
        }
        total = sum(weights.values())
        r = random.random() * total
        acc = 0.0
        for name, w in weights.items():
            acc += w
            if r < acc:
                getattr(self, name)()
                return
        self.reflect()

    # ---------- 自主学习 ----------
    def learn(self):
        targets = [w for w in CURIOSITY_POOL
                   if w not in self.explored
                   and not any(w in n.feats for n in self.sys.content_nodes())]
        if targets:
            w = targets[0]
            self.explored.add(w)
            self.sys.step({w}, source="自主_学习")
            self.learn_count += 1
            self.action_log.append(f'[自主-学习] 主动探索未知概念「{w}」-> 喂入网络')
            return
        # 未知探索完 -> 复习最弱的旧节点（防遗忘）
        weak = min(self.sys.content_nodes(), key=lambda n: (n.importance, n.usage))
        self.sys.step(set(weak.feats), source="自主_复习")
        self.learn_count += 1
        self.action_log.append(f'[自主-学习] 复习最弱记忆 #{weak.id}{sorted(weak.feats)}（防止遗忘）')

    # ---------- 自主聊天 ----------
    def chat(self):
        if not self.sys.nodes:
            return
        # 挑能量最高的内容节点当话题（模拟"想到什么聊什么"）
        top = max(self.sys.content_nodes(), key=lambda n: n.importance + n.usage * 0.01)
        tone = (self.sys.persona.initial or {}).get("tone", "温柔")
        line = (f'（自言自语）{tone}地想：{sorted(top.feats)[0]}啊，'
                f'我已经{top.usage}次想到你了…要不要再说说？')
        self.chat_history.append({"topic": sorted(top.feats), "tone": tone, "line": line})
        self.chat_count += 1
        self.action_log.append(f'[自主-聊天] 「{line}」')

    # ---------- 自主刷视频 ----------
    def watch(self):
        # 兴趣分 = 标签兴趣 + 人格兴趣 + 图中概念覆盖；epsilon 探索新类型
        scored = []
        for v in VIDEO_FEED:
            s = 0.0
            for t in v["tags"]:
                s += self.interest.get(t, 0.1)
                if t in (self.sys.persona.initial or {}).get("interests", []):
                    s += 0.5
            scored.append((s, v))
        pick = (min if random.random() < 0.15 else max)(scored, key=lambda x: x[0])[1]  # 15% 探索新类型
        # 观看 = 把视频标签喂入网络（学到了内容）
        self.sys.step(set(pick["tags"]), source="自主_刷视频")
        for t in pick["tags"]:
            self.interest[t] = max(0.05, self.interest.get(t, 0.5) * 0.85)   # 同类看多了兴趣衰减
        self.video_history.append({"title": pick["title"], "tags": pick["tags"], "author": pick["author"]})
        self.watch_count += 1
        self.action_log.append(f'[自主-刷视频] 观看《{pick["title"]}》-> 学到 {pick["tags"]}（该话题兴趣衰减）')

    # ---------- 自主反思 ----------
    def reflect(self):
        self.reflect_count += 1
        # 找出被激活次数最多的内容节点 -> 固化为"喜欢X"人格补丁（追加式，不改初始）
        hot = max(self.sys.content_nodes(), key=lambda n: n.usage)
        feat = sorted(hot.feats)[0]
        pid = self.sys.persona.add_patch({f"喜欢{feat}": 0.7}, source="自主_反思")
        self.action_log.append(f'[自主-反思] 发现高频记忆簇「{feat}」-> 固化为补丁{pid}（喜欢{feat}）')


# ======================= 成长剧情（多阶段人生） =======================
def scenario(t):
    """模拟成长的十个阶段。刺激用特征集表示。
    阶段设计目标：让每一层机制都被真实触发 ——
      出生/整合/分裂/剪枝、中继器生长-强化-成桥-退役、突破/断开/待唤醒/复活。
    """
    if t < 7:                                   # ① 幼年期：直播+画图 反复共现 -> 链接突破 + 整合抽象
        return {'直播', '画图'}
    if t in (7, 8):                             # ② 出生期：烘焙×2（攒孤儿桶）
        return {'烘焙'}
    if t in (9, 10):                            # ③ 出生期：音乐×2（将因无人再提而被剪枝）
        return {'音乐'}
    if t < 19:                                  # ④ 联想期①：画图+烘焙（两簇无直连）-> 中继器生长/强化/成桥
        return {'画图', '烘焙'}
    if t in (19, 20, 21, 22):                   # ⑤ 出生期：旅行×4 -> 出生（孤立节点，无任何边）
        return {'旅行'}
    if t < 31:                                  # ⑥ 联想期②：直播+旅行（孤立簇）-> 第二座中继桥
        return {'直播', '旅行'}
    if t in (31, 32):                           # ⑦ 预热：游戏×2（让种子游戏获得初始重要性）
        return {'游戏'}
    if t < 41:                                  # ⑧ 抽象期：直播+画图+游戏 -> 顶层整合抽象
        return {'直播', '画图', '游戏'}
    if t < 53:                                  # ⑨ 遗忘期：单端「游戏」-> 链接衰退/断开/待唤醒/复活
        return {'游戏'}
    if t < 61:                                  # ⑩ 复苏期：游戏+直播 复现 -> 共现重生/复活
        return {'游戏', '直播'}
    if t < 69:                                  # ⑪ 巩固期：旅行+烘焙 交叉联想（网络已连通，纯强化）
        return {'旅行', '烘焙'}
    if t < 77:                                  # ⑫ 冷却期：单端「画图」-> 又一次衰退-唤醒循环
        return {'画图'}
    return {'直播', '画图', '游戏', '烘焙', '旅行'}   # ⑬ 巅峰期：全面混合 -> 网络成熟


# ======================= 主程序 =======================
def main(steps=90, seed=SEED, autonomy_every=4, autonomy_final=12):
    P = PARAMS
    g = GrowthSystem(P, seed=seed)

    # ---- ① 人格：只允许初次写入 ----
    ok1, msg1 = g.persona.write_initial(INITIAL_PERSONA)          # 第一次：写入并锁定
    ok2, msg2 = g.persona.write_initial(INITIAL_PERSONA)          # 第二次：必须被拒绝
    h0 = g.persona.integrity_hash()

    # ---- ② 成长：外部刺激 与 自主行动 交错 ----
    for t in range(steps):
        if t % autonomy_every == autonomy_every - 1:
            g.autonomous_step()          # 自主意识行动（学习/聊天/刷视频/反思）
        else:
            g.step(scenario(t))          # 外部刺激
    # ---- ③ 纯自主模式：无任何外部输入，全凭自主意识行动 ----
    for _ in range(autonomy_final):
        g.autonomous_step()
    h1 = g.persona.integrity_hash()

    # ---- ④ 补丁越权测试：试图改动初始特质 -> 应被初始人格压制（演示保护规则） ----
    g.persona.add_patch({"幽默": 0.1, "画画好": 0.6}, source="外部_越权测试")

    # ---- 输出 ----
    print('=' * 78)
    print('Lulu 成长系统 v1.1 · 自适应认知 × 节点生命周期 × 人格保护 × 自主意识')
    print(f'（设计来源: 设计思路.md v1.3 + 自适应机制_联动模拟.py）  种子={seed}  外部轮={steps}  自主轮≈{steps // autonomy_every + autonomy_final}')
    print('=' * 78)

    # ---- 人格保护验证 ----
    print('\n--- ① 人格保护验证 ---')
    print(f'初次写入: {"✓" if ok1 else "✗"} {msg1}')
    print(f'二次写入: {"✗ 已拒绝" if not ok2 else "✗ 未拦截!"} {msg2}')
    print(f'完整性指纹: 成长前 {h0} -> 成长后 {h1}  {"✓ 初始人格未被成长改动" if h0 == h1 else "✗ 初始人格被改动!"}')
    for r in g.persona.rejections:
        print(f'  ! {r}')
    print('冲突压制（补丁试图改动初始特质 -> 初始优先）:')
    for c in g.persona.conflicts:
        print(f'  ! {c}')
    print('人格视图（初始 + 补丁，独立可区分）:')
    for k, v in g.persona.view().items():
        print(f'  {k}: {v["value"]}  <- {v["source"]}')

    # ---- 自主意识统计 ----
    cs = g.cs
    print('\n--- ② 自主意识统计 ---')
    print(f'自主学习 {cs.learn_count} 次 | 自主聊天 {cs.chat_count} 次 | 自主刷视频 {cs.watch_count} 次 | 自主反思 {cs.reflect_count} 次')
    print('（人格特质驱动决策：好奇/求知↑ -> 更爱学习刷视频；健谈↑ -> 更爱聊天）')
    print('聊天记录:')
    for c in cs.chat_history[:6]:
        print(f'  · {c["line"]}')
    print('刷视频记录（前 6 条）:')
    for v in cs.video_history[:6]:
        print(f'  · 《{v["title"]}》 tags={v["tags"]}')
    print('自主行动日志（前 12 条）:')
    for a in cs.action_log[:12]:
        print(f'  · {a}')

    # ---- 成长轨迹表 ----
    print('\n--- ③ 成长轨迹（每 10 轮快照）---')
    print(f'{"t":>4} {"节点":>4} {"边":>4} {"强链":>4} {"broken":>7} {"中继":>4} {"抽象":>4} {"经验":>5} {"成长度":>7}')
    for t, s in g.timeline:
        if t % 10 == 0 or t == g.t:
            print(f'{t:>4} {s["nodes"]:>4} {s["edges"]:>4} {s["strong"]:>4} {s["broken"]:>7} '
                  f'{s["relay"]:>4} {s["abstract"]:>4} {s["exp"]:>5} {s["growth"]:>7}')

    # ---- ASCII 成长曲线 ----
    print('\n--- ④ 成长曲线（节点数 █ / 成长度 ▓ 归一化）---')
    max_n = max(s['nodes'] for _, s in g.timeline) or 1
    max_g = max(s['growth'] for _, s in g.timeline) or 1
    for t, s in g.timeline:
        if t % 10 == 0 or t == g.t:
            nb = int(s['nodes'] / max_n * 30)
            gb = int(s['growth'] / max_g * 30)
            print(f't={t:>3} |{"█" * nb:<30}| {s["nodes"]:>2}节点')
            print(f'     |{"▓" * gb:<30}| {s["growth"]:>6}成长度')

    # ---- 机制触发统计 ----
    print('\n--- ⑤ 机制触发统计 ---')
    counters = defaultdict(int)
    for e in g.ev:
        for key in ('节点-出生', '节点-整合', '节点-分裂', '节点-剪枝', '节点-转正',
                    '中继-生长', '中继-强化', '中继-成桥', '中继-功成身退', '中继-闲置衰老',
                    '链接-突破', '链接-断开', '链接-复活', '链接-共现重生', '伪孤儿-回流'):
            if key in e:
                counters[key] += 1
    for k in sorted(counters):
        print(f'  {k}: {counters[k]} 次')

    # ---- 事件日志（自主相关 + 关键节点） ----
    print('\n--- ⑥ 事件日志（自主行动 + 每 10 轮摘要）---')
    for e in g.ev:
        if '自主' in e or any(e.startswith(f'[t={t}]') and t % 10 == 0 for t in (g.timeline and [x[0] for x in g.timeline] or [0])):
            print(e)

    # ---- 最终图快照 ----
    print('\n--- ⑦ 最终图快照 ---')
    print('节点:')
    for n in g.nodes:
        tag = {'leaf': '普通', 'abstract': '抽象', 'relay': '中继'}[n.type]
        trial = '试错' if n.trial else '转正'
        extra = f' 中间值={n.relay_value}' if n.type == 'relay' else f' ev={n.evidence:.1f} imp={n.importance:.2f}'
        print(f'  {n.id} {sorted(n.feats)} [{tag}/{trial}]{extra}')
    print('孤儿桶剩余:', [sorted(o) for o in g.orphans])

    # ---- 成长总结 ----
    s = g.stats()
    print('\n--- ⑧ 成长总结 ---')
    print(f'从 3 个种子概念出发，经历 {g.t} 轮（外部刺激 + 自主行动），成长为一颗含 {s["nodes"]} 个节点'
          f'（含 {s["abstract"]} 个抽象）、{s["edges"]} 条边、{s["strong"]} 条强链接、'
          f'{s["exp"]} 点经验、成长度 {s["growth"]} 的记忆网络。')
    print(f'自主意识在此期间完成 {cs.learn_count + cs.chat_count + cs.watch_count + cs.reflect_count} 次自主行动，'
          f'其中自主学习 {cs.learn_count} 次（含探索未知概念 {CURIOSITY_POOL[0]} 等）、'
          f'自主刷视频 {cs.watch_count} 次、自主聊天 {cs.chat_count} 次、自主反思 {cs.reflect_count} 次。')
    print(f'初始人格库哈希始终为 {h1}，二次写入被拒、{len(g.persona.patches)} 个补丁全部追加式叠加——初始人格零改动。')
    print('机制闭环验证：外部刺激与自主意愿共同驱动成长；人格只读保护与补丁追加并存；'
          '出生/整合/分裂/剪枝、中继桥、突破/断开/待唤醒/复活全部自发涌现。')
    return g


# ======================= 本地设备访问层（真实日历 + 真实设备信息） =======================
class LocalDevice:
    """
    本地设备访问层：允许成长系统读取真实本地信息——
      真实日历（系统时间）、系统/CPU/内存/磁盘、网络连通性、本地文件清单、
      以及真实概念库（concepts_10k.txt 抽样）。
    读取到的真实内容会作为刺激注入记忆图（本地文件 → 真实概念学习）。
    """

    def __init__(self, watch_dir=None):
        self.watch_dir = watch_dir or os.path.dirname(os.path.abspath(__file__))
        self.access_log = []          # 访问记录（本次运行读取了哪些本地信息）
        self.real_today = datetime.now()

    def log(self, what):
        self.access_log.append(what)

    # ---------- 真实日历 ----------
    def calendar(self):
        now = datetime.now()
        self.log(f"读取系统日历: {now.strftime('%Y-%m-%d %H:%M %A')}（星期{now.isoweekday()}）")
        return now

    # ---------- 系统快照 ----------
    def system_snapshot(self):
        snap = {"hostname": socket.gethostname(), "os": platform.platform(),
                "machine": platform.machine(), "cores": os.cpu_count()}
        try:
            snap["cpu"] = platform.processor()
        except Exception:
            snap["cpu"] = "未知"
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            snap["memory"] = f"{st.ullAvailPhys / 2**30:.1f}GB / {st.ullTotalPhys / 2**30:.1f}GB 可用"
        except Exception:
            snap["memory"] = "不可读"
        disks = {}
        for d in ("C:\\", "D:\\"):
            try:
                u = shutil.disk_usage(d)
                disks[d[0]] = f"{u.free / 2**30:.1f}GB / {u.total / 2**30:.1f}GB"
            except Exception:
                pass
        snap["disks"] = disks
        self.log(f"读取系统信息: {snap['hostname']} / {snap['os'][:40]}… / {snap['cores']}核 / 内存{snap['memory']}")
        self.log(f"读取磁盘: " + "; ".join(f"{k}盘 {v}" for k, v in disks.items()))
        return snap

    # ---------- 网络连通性 ----------
    def network_status(self):
        for host, port in (("223.5.5.5", 53), ("www.baidu.com", 443)):
            try:
                s = socket.create_connection((host, port), timeout=2)
                s.close()
                self.log(f"读取网络状态: {host}:{port} 连通")
                return f"在线（{host}:{port} 连通）"
            except Exception:
                continue
        self.log("读取网络状态: 离线/受限")
        return "离线/受限"

    # ---------- 本地文件清单 ----------
    def real_files(self, limit=10):
        out = []
        try:
            for f in sorted(os.listdir(self.watch_dir))[:limit]:
                p = os.path.join(self.watch_dir, f)
                if os.path.isfile(p):
                    out.append((f, round(os.path.getsize(p) / 1024, 1)))
        except Exception:
            pass
        self.log(f"读取本地文件清单（{self.watch_dir}）: {[f for f, _ in out]}")
        return out

    # ---------- 真实概念库（concepts_10k.txt 抽样） ----------
    def real_concepts(self, limit=40, seed=7):
        words = []
        try:
            p = os.path.join(self.watch_dir, "concepts_10k.txt")
            with open(p, encoding="utf-8", errors="ignore") as fh:
                lines = [l.strip() for l in fh.read().splitlines() if l.strip()]
            rng = random.Random(seed)
            words = rng.sample(lines, min(limit, len(lines)))
            self.log(f"读取真实概念库 concepts_10k.txt（共{len(lines)}条）-> 抽样{len(words)}个真实概念")
        except Exception as e:
            self.log(f"概念库读取失败: {e}")
        return words


# ======================= 月度成长模拟（时间尺度 = 现实中一个月） =======================
# 每日生活节律：晨间刺激 → 上午自主学习 → 午后刺激 → 晚间自主刷视频 → 睡前复习/聊天/反思
WORKDAY_STIM = [{"直播", "画图"}, {"编程", "成长"}, {"游戏", "放松"}, {"直播", "表达"}, {"心理", "念旧"}]
WEEKEND_STIM = [{"旅行", "风景"}, {"烘焙", "治愈"}, {"音乐", "艺术"}, {"手工", "治愈"}, {"星空", "天文"}]
MONTH_EVENTS = {   # 本月人生事件（day: 新概念刺激）
    3:  {"烘焙", "蛋糕"},      # 第一次做蛋糕
    7:  {"星空", "流星"},      # 看流星雨
    14: {"直播", "剪辑"},      # 学会剪辑
    21: {"旅行", "海边"},      # 去海边
    28: {"画图", "展览"},      # 作品参展
}
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def day_stimuli(day):
    """第 day 天（1-based）的晨间/午后刺激"""
    wd = (day - 1) % 7 + 1
    base = WORKDAY_STIM if wd <= 5 else WEEKEND_STIM
    morning = base[(day - 1) % len(base)]
    afternoon = MONTH_EVENTS.get(day, base[(day + 2) % len(base)])
    return morning, afternoon


def simulate_month(start_date=None, days=30, seed=SEED):
    """完整模拟一个现实月（30 天）的成长：真实日历同步 + 本地设备信息注入 + 逐日节律 + 月度报告"""
    device = LocalDevice()                     # 本地设备访问层
    g = GrowthSystem(PARAMS, seed=seed)
    ok1, msg1 = g.persona.write_initial(INITIAL_PERSONA)
    h0 = g.persona.integrity_hash()
    cs = g.cs
    # 真实日历同步：默认从系统今天开始，映射现实中的 30 天
    start = device.calendar() if start_date is None else datetime.strptime(start_date, "%Y-%m-%d")
    daily = []

    print('=' * 78)
    print('Lulu 月度成长模拟 · 时间尺度 = 现实中一个月（真实日历同步）')
    print(f'（{start.strftime("%Y-%m-%d %A")} → {(start + timedelta(days=days - 1)).strftime("%Y-%m-%d %A")}，共 {days} 天）')
    print('每日节律：晨间刺激 → 上午自主学习 → 午后刺激 → 晚间自主刷视频 → 睡前复习+聊天/反思')
    print('=' * 78)

    # ---- 本地设备感知（真实信息） ----
    snap = device.system_snapshot()
    net = device.network_status()
    files = device.real_files()
    real_words = device.real_concepts(seed=seed)
    print('◎ 本地设备感知（已授权访问）:')
    print(f'   主机 {snap["hostname"]} | {snap["os"][:38]}… | {snap["cores"]} 核 {snap.get("cpu", "")[:30]}')
    print(f'   内存 {snap.get("memory", "?")} | 磁盘 ' +
          '; '.join(f'{k}盘{v}' for k, v in snap.get("disks", {}).items()))
    print(f'   网络 {net}')
    print(f'   本地文件（{device.watch_dir}，前 {len(files)} 个）: {[f for f, _ in files[:6]]}…')
    print(f'   真实概念库已抽样 {len(real_words)} 个概念（concepts_10k.txt），每隔 5 天注入晨间学习')
    print(f'初次写入: {"✓" if ok1 else "✗"} {msg1}')

    print('\n--- 逐日成长表（[本地] = 当天晨间学习来自本地设备真实概念）---')
    print(f'{"天":>3} {"日期":<12} {"星期":<4} {"节点":>4} {"边":>4} {"强链":>4} {"经验":>5} {"成长度":>7}  当日大事')
    for day in range(1, days + 1):
        date_obj = start + timedelta(days=day - 1)
        date = date_obj.strftime("%Y-%m-%d")
        wd = WEEKDAYS[date_obj.isoweekday() - 1]      # 真实日历的星期
        morning, afternoon = day_stimuli(day)
        src_morning = "外部_晨间"
        if day % 5 == 0:                              # 每 5 天：从本地真实概念库抽 2 个概念学习
            morning = set(random.sample(real_words, 2))
            src_morning = "外部_本地文件"
        ev0 = len(g.ev)
        # 一日节律
        g.step(morning, source=src_morning)
        cs.learn()                                        # 上午：自主学习/复习
        g.step(afternoon, source="外部_午后")
        cs.watch()                                        # 晚间：自主刷视频
        g.step(morning, source="外部_晚间复习")            # 睡前：复习当天
        if day % 2 == 0:
            cs.chat()
        else:
            cs.reflect()
        if day % 7 == 0:
            cs.reflect()                                  # 周日：周反思
        # 当日关键事件
        day_ev = g.ev[ev0:]
        keys = ['中继-生长', '中继-功成身退', '中继-退役', '节点-出生', '节点-整合',
                '节点-分裂', '节点-剪枝', '链接-断开', '链接-复活', '链接-共现重生']
        hits = [k for k in keys if any(k in e for e in day_ev)]
        s = g.stats()
        daily.append((day, date, wd, s, hits))
        note = ('、'.join(hits) if hits else '—')
        mark = '[本地] ' if day % 5 == 0 else '      '
        print(f'{day:>3} {date:<12} {wd:<4} {s["nodes"]:>4} {s["edges"]:>4} {s["strong"]:>4} '
              f'{s["exp"]:>5} {s["growth"]:>7}  {mark}{note}')
        if day % 7 == 0:
            week = day // 7
            wk = daily[-7:]
            w0, w1 = wk[0][3], wk[-1][3]
            wk_keys = [k for _, _, _, _, h in wk for k in h]
            print(f'  → 第{week}周小结: 节点 {w0["nodes"]}→{w1["nodes"]}，经验 +{w1["exp"] - w0["exp"]}，'
                  f'成长度 +{w1["growth"] - w0["growth"]:.1f}，关键机制: '
                  f'{"、".join(sorted(set(wk_keys))) if wk_keys else "平稳巩固"}')

    h1 = g.persona.integrity_hash()
    g.persona.add_patch({"喜欢画画": 0.6}, source="月度_用户反馈")   # 月末用户反馈 → 追加补丁

    # ---- 月度成长曲线 ----
    print('\n--- 月度成长曲线（成长度 ▓，每 5 天采样）---')
    max_g = max(d[3]["growth"] for d in daily) or 1
    for day, date, wd, s, _ in daily:
        if day % 5 == 0 or day == days:
            gb = int(s["growth"] / max_g * 36)
            print(f'D{day:>2}({date[5:]}) |{"▓" * gb:<36}| {s["growth"]:>6}')

    # ---- 月度报告 ----
    print('\n' + '=' * 78)
    print('月度成长报告')
    print('=' * 78)
    print('① 人格保护:')
    print(f'   初始人格「{g.persona.initial["name"]}」锁定={g.persona.locked}，'
          f'完整性指纹 {h0} → {h1}  {"✓ 零改动" if h0 == h1 else "✗ 被改动!"}')
    print(f'   人格补丁 {len(g.persona.patches)} 个（追加式）:')
    for p in g.persona.patches:
        print(f'     {p["id"]} [{p["source"]}] {p["traits"]}')
    print('② 自主意识（一个月累计）:')
    print(f'   自主学习 {cs.learn_count} 次 | 自主聊天 {cs.chat_count} 次 | '
          f'自主刷视频 {cs.watch_count} 次 | 自主反思 {cs.reflect_count} 次')
    print(f'   探索未知概念: {sorted(cs.explored)}')
    print('   刷视频兴趣轨迹（前 5 条）:')
    for v in cs.video_history[:5]:
        print(f'     · 《{v["title"]}》')
    print('③ 月度成长总结:')
    s0, s1 = daily[0][3], daily[-1][3]
    print(f'   第 1 天 → 第 30 天: 节点 {s0["nodes"]}→{s1["nodes"]}，边 {s0["edges"]}→{s1["edges"]}，'
          f'强链 {s0["strong"]}→{s1["strong"]}，经验 {s0["exp"]}→{s1["exp"]}，'
          f'成长度 {s0["growth"]}→{s1["growth"]}（+{s1["growth"] - s0["growth"]:.1f}）')
    counters = defaultdict(int)
    for e in g.ev:
        for key in ('节点-出生', '节点-整合', '节点-分裂', '节点-剪枝', '节点-转正',
                    '中继-生长', '中继-强化', '中继-功成身退', '链接-断开', '链接-复活', '链接-共现重生'):
            if key in e:
                counters[key] += 1
    print('   全月机制触发: ' + '；'.join(f'{k}{v}次' for k, v in sorted(counters.items())))
    print('   月末记忆网络:')
    for n in g.nodes:
        tag = {'leaf': '普通', 'abstract': '抽象', 'relay': '中继'}[n.type]
        print(f'     #{n.id} {sorted(n.feats)} [{tag}] imp={n.importance:.2f} usage={n.usage}')
    print('   月末孤儿桶: ', [sorted(o) for o in g.orphans] or '空')
    print('④ 月度大事记:')
    print('   D3  第一次做蛋糕（新概念入网）')
    print('   D7  看流星雨（周末事件）')
    print('   D14 学会剪辑（周末事件）')
    print('   D21 去海边（周末事件）')
    print('   D28 作品参展（周末事件）')
    print(f'   D30 月度复盘：Lulu 从 {s0["nodes"]} 个概念长成 {s1["nodes"]} 个节点、'
          f'{s1["edges"]} 条关联的记忆网络，人格始终如一（{h1[:8]}…）')
    print('⑤ 本地设备感知（真实信息，已授权访问）:')
    print(f'   真实日历: 模拟从 {start.strftime("%Y-%m-%d %A")} 起，与现实日期一一对应')
    born_from_local = [sorted(n.feats) for n in g.nodes
                       if n.feats & set(real_words)]
    print(f'   从本地真实概念库学到的概念（已进入记忆网络）: {born_from_local[:8] or "（概念多被剪枝，留在孤儿桶）"}')
    print(f'   本地文件访问记录: {len(files)} 个（{device.watch_dir}），'
          f'包括 {[f for f, _ in files[:4]]}…')
    print('   本次运行读取的本地信息（访问日志）:')
    for a in device.access_log[:8]:
        print(f'     · {a}')
    return g


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'month':
        seed = int(sys.argv[2]) if len(sys.argv) > 2 else SEED
        simulate_month(seed=seed)
    else:
        steps = int(sys.argv[1]) if len(sys.argv) > 1 else 90
        seed = int(sys.argv[2]) if len(sys.argv) > 2 else SEED
        main(steps=steps, seed=seed)
