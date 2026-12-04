# -*- coding: utf-8 -*-
"""
自适应机制 · 节点产生 + 链接生命周期（1.4 三层记忆版）
========================================================
在 1.3 基础上改造：让节点和链接"存在时间足够长"。

核心改动（对应"三层记忆"设计）：
  1. 睡而不死：试错期证据不足的节点不再真删除，改为休眠(dormant)；
     强链接跌破阈值不再"断开即等死"，转成 dormant，结构保留、不再衰减。
  2. 三层分层：active(活跃,几乎不衰减) / dormant(休眠,不衰减,唤醒门槛更高)
     / archive(归档,不参与日常点火,高强度刺激才能捞回)。
  3. 唤醒即满血：任何共现/强刺激命中 dormant 或 archive -> 立刻回 active，
     链接强度拉到 wake_strength，节点满血复活并带回原有关系。
  4. 瘦身策略：边剪枝(每节点只保留 Top-K 强边)、休眠簇归纳压缩(合并成抽象节点)、
     真遗忘兜底(归档后长期闲置且证据极低才真正删除，给图一个物理下界)。

1.3 的"断开(broken)/回收"全部保留为可逆状态，不再让长出来的结构白长。
"""
import json
import random
import uuid
from collections import defaultdict
from datetime import datetime


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def jac(a, b):
    u = a | b
    return len(a & b) / len(u) if u else 0.0


class Link:
    """链接：积累 -> 突破 -> 衰退 -> 休眠 -> 唤醒/归档 -> 真遗忘(兜底)"""

    def __init__(self, pair, P):
        self.pair = pair
        self.P = P
        self.strength = 0.0
        self.contrib = 0.0
        self.state = 'soft'            # soft / strong / broken
        self.layer = 'active'          # active / dormant / archive
        self.revive_cnt = 0
        self.wake_cnt = 0
        self.last_wake = -999
        self.idle = 0                  # 闲置轮次（驱动下沉/归档/遗忘）
        self.dead = False              # 真遗忘标记

    def tick(self, t, ev):
        self.idle += 1
        # 只有活跃层且未断开的链接才衰减（贡献分护甲：越重要睡得越浅）
        if self.layer == 'active' and self.state != 'broken' and self.strength > 0:
            decay = self.P['base_decay'] / (1.0 + self.contrib * self.P['decay_buff'])
            self.strength -= decay
        # 状态跌落：强 -> 断(休眠)，结构保留，不再继续衰减
        if self.state == 'strong' and self.strength < self.P['drop_threshold']:
            self.state = 'broken'
            self.layer = 'dormant'
            self.idle = 0
            ev.append(f'  [链接-休眠] {self.pair} 强度{self.strength:.2f} -> broken(结构保留,不再衰减)')
            self.revive_cnt = self.wake_cnt = 0
        elif self.state == 'soft' and self.strength < 0.0:
            self.strength = 0.0
        # 下沉：活跃层闲置过久 -> 沉睡
        if self.layer == 'active' and self.idle >= self.P['sleep_after']:
            self.layer = 'dormant'
            self.idle = 0
            ev.append(f'  [链接-沉睡] {self.pair} 闲置{self.P["sleep_after"]}轮 -> dormant(不衰减)')
        # 归档：沉睡过久且贡献低 -> 挪出活跃图（不删）
        elif self.layer == 'dormant' and self.idle >= self.P['archive_after'] \
                and self.contrib < self.P['archive_contrib']:
            self.layer = 'archive'
            self.idle = 0
            ev.append(f'  [链接-归档] {self.pair} 长期沉睡且低贡献 -> archive(可捞回)')
        # 真遗忘兜底：归档过久 -> 物理删除
        elif self.layer == 'archive' and self.idle >= self.P['forget_after']:
            self.dead = True
            ev.append(f'  [链接-遗忘] {self.pair} 归档闲置过久 -> 真删除(兜底)')

    def coact(self, t, ev):
        # 任何共现 -> 唤醒回活跃，满血
        if self.layer != 'active':
            old = self.layer
            self.layer = 'active'
            self.idle = 0
            self.strength = max(self.strength, self.P['wake_strength'])
            ev.append(f'  [链接-唤醒] {self.pair} 从{old}唤醒 -> active, 强度拉到{self.strength:.2f}')
        if self.state == 'broken':
            # 断链一次共现即复活（1.3 要攒 revive_coact 次）
            self.revive_cnt += 1
            self.strength += 1.0
            if self.revive_cnt >= self.P['revive_coact']:
                self.state = 'soft'
                ev.append(f'  [链接-重生] {self.pair} 断后共现{self.revive_cnt}次 -> 复活回软链接')
                self.revive_cnt = 0
            return
        gain = self.P['strong_gain'] if self.state == 'strong' else 1.0
        self.strength += gain
        self.contrib += 0.1
        if self.state == 'soft' and self.strength >= self.P['break_threshold']:
            self.state = 'strong'
            ev.append(f'  [链接-突破] {self.pair} 强度{self.strength:.2f} -> 强链接(权重x{self.P["strong_gain"]})')

    def single(self, t, ev):
        # 单端触发通道：沉睡链接被单端顶一下，攒够唤醒次数回软
        if self.layer == 'dormant' and t - self.last_wake >= self.P['wake_cooldown']:
            self.last_wake = t
            self.wake_cnt += 1
            self.strength = max(self.strength, 0.5)
            if self.wake_cnt >= self.P['wake_limit']:
                self.layer = 'active'
                self.state = 'soft'
                self.strength = max(self.strength, self.P['wake_strength'])
                self.idle = 0
                self.wake_cnt = 0
                ev.append(f'  [链接-复活] {self.pair} 待唤醒攒够{self.P["wake_limit"]}次 -> 复活回软链接')
            else:
                ev.append(f'  [链接-待唤醒] {self.pair} 第{self.wake_cnt}次单端触发 -> 顶到0.5')


class Node:
    """概念节点：整合/分裂/出生三种来源，带试错期；1.4 增加三层分层"""

    def __init__(self, nid, feats, trial=True, evidence=0.0, abstract=False):
        self.id = nid
        self.feats = set(feats)
        self.abstract = abstract
        self.trial = trial
        self.evidence = evidence
        self.age = 0
        self.history = []
        self.usage_count = 0
        self.last_active = None
        self.layer = 'active'          # active / dormant / archive
        self.idle = 0                  # 闲置轮次
        self.dead = False              # 真遗忘标记

    def name(self):
        return "+".join(sorted(self.feats)) if not self.abstract else "抽象:" + "+".join(sorted(self.feats))


class LifecycleGraph:
    """文本化图演化引擎：feed(text, tags) -> 节点/链接自动演化 -> export() 对齐存储格式"""

    def __init__(self, P=None):
        self.P = P or dict(
            act_threshold=0.4,           # 激活匹配阈值(Jaccard, active层)
            wake_threshold=0.6,          # 沉睡节点唤醒阈值(要更强烈的刺激)
            rescue_threshold=0.8,        # 归档节点捞回阈值(高强度刺激才醒)
            pseudo_orphan_cov=0.5,       # 伪孤儿覆盖率 -> 回流
            orphan_cluster_jac=0.3,      # 孤儿聚类相似度
            orphan_cluster_min=2,        # 簇内输入 >= 此值才开坑
            spawn_batch=4,               # 孤儿桶攒够多少个触发聚类
            break_threshold=3.0,         # 突破阈值
            drop_threshold=2.0,          # 断开阈值(降到 -> broken 休眠)
            strong_gain=1.2,             # 强链接共现放大
            base_decay=0.12,             # 基础衰减率(文本场景更慢)
            decay_buff=0.2,
            wake_cooldown=3,
            wake_limit=3,
            revive_coact=1,              # 1.4: 断链一次共现即复活
            wake_strength=2.2,           # 1.4: 唤醒时的强度底线(接近突破阈值)
            sleep_after=30,              # 1.4: 闲置多少轮 -> 沉睡
            archive_after=60,            # 1.4: 沉睡后再闲置多少轮 -> 归档
            archive_contrib=0.6,         # 1.4: 链接归档的贡献阈值
            archive_evidence=3.0,        # 1.4: 节点归档的证据阈值
            forget_after=100,            # 1.4: 归档后再闲置多少轮 -> 真遗忘
            forget_evidence=1.0,         # 1.4: 真遗忘的证据阈值
            top_k_edges=3,               # 1.4: 每个节点保留的强边数(瘦身)
            compress_jac=0.50,           # 1.4: 休眠簇合并相似度(半数特征重合即合并)
            trial_age=15,
            trial_evidence=5.0,
            split_min_history=6,
            split_min_union=4,
            split_cov_ratio=0.6,
            integrate_coact=3,
        )
        self.nodes = []
        self.links = {}
        self.orphans = []
        self.co = defaultdict(int)
        self.ev = []
        self.t = 0

    # ---------- 基本操作 ----------
    def _new_id(self, prefix="N"):
        return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

    def add_node(self, feats, abstract=False, trial=True, evidence=0.0):
        n = Node(self._new_id(), feats, trial=trial, evidence=evidence, abstract=abstract)
        self.nodes.append(n)
        return n

    def by_id(self, i):
        for n in self.nodes:
            if n.id == i:
                return n
        return None

    def link(self, i, j):
        k = tuple(sorted((i, j)))
        if k not in self.links:
            self.links[k] = Link(k, self.P)
        return self.links[k]

    # ---------- 输入入口 ----------
    def feed(self, text, tags=None):
        """喂一条输入：text 用于记录，tags 作为特征集合"""
        tags = list(tags) if tags else []
        if not tags:
            tags = [w for w in text.replace("，", " ").replace("。", " ").split() if w]
        inp = set(tags)
        self.t += 1
        self._age_nodes()
        self.ev.append(f"[输入#{self.t}] {text} 特征={sorted(inp)}")

        act = []
        for n in self.nodes:
            thr = self.P['rescue_threshold'] if n.layer == 'archive' else \
                  (self.P['wake_threshold'] if n.layer == 'dormant' else self.P['act_threshold'])
            s = jac(n.feats, inp)
            if s >= thr:
                act.append((n, s))
                if n.layer != 'active':
                    old = n.layer
                    n.layer = 'active'
                    n.idle = 0
                    self.ev.append(f'  [节点-唤醒] #{n.id[:8]} 从{old}唤醒 -> active')
        if not act:
            self.handle_orphan(inp, text)
        else:
            self._activate(act, inp, text)
        # 单端激活 -> 待唤醒通道
        if act:
            ids = [n.id for n, _ in act]
            for n, _ in act:
                for m in self.nodes:
                    if m.id != n.id and m.id not in ids:
                        lk = self.link(n.id, m.id)
                        if lk.layer != 'active':
                            lk.single(self.t, self.ev)
        # 全图衰退 + 下沉/归档/遗忘
        for lk in self.links.values():
            lk.tick(self.t, self.ev)
        self._collect_dead()
        # 试错期结算（1.4: 证据不足 -> 休眠而非删除）
        self._settle_trials()
        # 瘦身：休眠/归档层边剪枝
        self.prune_edges()
        # 记录使用
        for n, _ in act:
            n.usage_count += 1
            n.last_active = now_str()

    def idle_steps(self, k):
        """推进 k 轮空窗期：只走老化/下沉/归档/遗忘，不喂输入"""
        for _ in range(k):
            self.t += 1
            self._age_nodes()
            for lk in self.links.values():
                lk.tick(self.t, self.ev)
            self._collect_dead()
            self._settle_trials()
        self.prune_edges()

    def _age_nodes(self):
        for n in self.nodes:
            n.age += 1
            n.idle += 1
            # 下沉：active 闲置过久 -> 沉睡
            if n.layer == 'active' and n.idle >= self.P['sleep_after']:
                n.layer = 'dormant'
                n.idle = 0
                self.ev.append(f'  [节点-沉睡] #{n.id[:8]} 闲置{self.P["sleep_after"]}轮 -> dormant(不衰减,要更强烈刺激才醒)')
            # 归档：沉睡过久且证据低 -> 挪出活跃图
            elif n.layer == 'dormant' and n.idle >= self.P['archive_after'] \
                    and n.evidence < self.P['archive_evidence']:
                n.layer = 'archive'
                n.idle = 0
                self.ev.append(f'  [节点-归档] #{n.id[:8]} 长期沉睡且证据低({n.evidence:.1f}) -> archive(可捞回)')
            # 真遗忘兜底：归档过久且证据极低 -> 物理删除
            elif n.layer == 'archive' and n.idle >= self.P['forget_after'] \
                    and n.evidence < self.P['forget_evidence']:
                n.dead = True
                self.ev.append(f'  [节点-遗忘] #{n.id[:8]} 归档闲置过久且证据极低 -> 真删除(兜底)')

    def _collect_dead(self):
        dead_links = [k for k, lk in self.links.items() if lk.dead]
        for k in dead_links:
            del self.links[k]
        dead_nodes = [n for n in self.nodes if n.dead]
        for n in dead_nodes:
            self.nodes.remove(n)
            for k in [k for k in self.links if n.id in k]:
                del self.links[k]

    # ---------- 孤儿：伪孤儿回流 + 真孤儿开坑 ----------
    def handle_orphan(self, inp, text):
        covs = [(n, len(inp & n.feats) / len(inp)) for n in self.nodes]
        if covs:
            best, bc = max(covs, key=lambda x: x[1])
            if bc >= self.P['pseudo_orphan_cov']:
                best.evidence += 0.5
                best.history.append(inp)
                if best.layer != 'active':
                    best.layer = 'active'
                    best.idle = 0
                self.ev.append(f'  [伪孤儿-回流] {sorted(inp)} 被#{best.id[:8]}{sorted(best.feats)}覆盖{bc:.2f} -> 喂给#{best.id[:8]}')
                return
        self.orphans.append(inp)
        self.ev.append(f'  [真孤儿-攒桶] {sorted(inp)} (桶内{len(self.orphans)}个)')
        if len(self.orphans) >= self.P['spawn_batch']:
            self.spawn()

    def spawn(self):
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
                self.ev.append(f'  [孤儿-留桶] 只出现{len(cl)}次 -> 继续积累')
                continue
            n = self.add_node(set().union(*cl), trial=True, evidence=0.0)
            self.ev.append(f'  [节点-出生] 孤儿簇{sorted(n.feats)} 出现{len(cl)}次 -> #{n.id[:8]} 试错期')

    # ---------- 激活处理：整合 / 分裂 ----------
    def _activate(self, act, inp, text):
        best = max(act, key=lambda x: x[1])[0]
        ids = [n.id for n, _ in act]
        for n, _ in act:
            n.evidence += 1.0
            n.history.append(inp)
            n.idle = 0
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                self.link(ids[i], ids[j]).coact(self.t, self.ev)

        # 整合 -> 抽象节点（天生强链接）
        self.co[tuple(sorted(ids))] += 1
        if len(ids) >= 2 and self.co[tuple(sorted(ids))] >= self.P['integrate_coact']:
            self.co[tuple(sorted(ids))] = 0
            merged = set()
            for n, _ in act:
                merged |= n.feats
            if not any(n.abstract and n.feats == merged for n in self.nodes):
                m = self.add_node(merged, abstract=True, trial=True, evidence=10.0)
                self.ev.append(f'  [节点-整合] {tuple(sorted(ids))} -> 抽象#{m.id[:8]}{sorted(merged)}')
                for n, _ in act:
                    lk = self.link(m.id, n.id)
                    lk.strength = max(lk.strength, 5.0)
                    lk.state = 'strong'
                    lk.contrib = 1.0
                    self.ev.append(f'    [联动] 抽象#{m.id[:8]} 与 #{n.id[:8]} 天生强链接')

        # 分裂：管太杂 -> 裂成两个子节点 + 链接转移
        if not best.abstract and len(best.history) >= self.P['split_min_history']:
            union = set()
            for h in best.history:
                union |= h
            if len(union) >= self.P['split_min_union'] and \
                    len(best.feats & union) / len(union) < self.P['split_cov_ratio']:
                fl = sorted(union)
                mid = len(fl) // 2
                c1, c2 = set(fl[:mid]), set(fl[mid:])
                if len(c1) and len(c2):
                    ev0 = best.evidence / 2
                    self.nodes.remove(best)
                    n1 = self.add_node(c1, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
                    n2 = self.add_node(c2, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
                    self.ev.append(f'  [节点-分裂] #{best.id[:8]} 覆盖{len(best.feats & union)}/{len(union)} -> '
                                   f'#{n1.id[:8]}{sorted(c1)} + #{n2.id[:8]}{sorted(c2)}')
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
                    self.ev.append(f'    [联动] 双子#{n1.id[:8]}-#{n2.id[:8]} 软链接(3.0)')

    # ---------- 试错期结算（1.4: 证据不足 -> 休眠而非删除） ----------
    def _settle_trials(self):
        for n in list(self.nodes):
            if n.trial and n.age >= self.P['trial_age']:
                if n.evidence < self.P['trial_evidence']:
                    n.trial = False
                    n.layer = 'dormant'
                    n.idle = 0
                    self.ev.append(f'  [节点-休眠] #{n.id[:8]} 证据不足({n.evidence:.1f}) -> 不删除,转休眠待唤醒')
                else:
                    n.trial = False
                    self.ev.append(f'  [节点-转正] #{n.id[:8]} 证据充足({n.evidence:.1f}) -> 转正')

    # ---------- 瘦身：边剪枝（休眠/归档层只留 Top-K 强边） ----------
    def prune_edges(self):
        # 统计每个节点的边
        per_node = defaultdict(list)
        for k, lk in self.links.items():
            for nid in k:
                if self.by_id(nid):
                    per_node[nid].append((k, lk))
        changed = False
        for nid, items in per_node.items():
            n = self.by_id(nid)
            if n is None or n.layer == 'active':
                continue
            # 只留 contrib 最高的 top_k_edges 条为 archive 以下，其余降 archive
            # 保护：链接另一端若是 active 节点，不降级（活跃连接不该被剪）
            items.sort(key=lambda x: -x[1].contrib)
            for k, lk in items[self.P['top_k_edges']:]:
                other_id = k[0] if k[1] == nid else k[1]
                other = self.by_id(other_id)
                if other is not None and other.layer == 'active':
                    continue
                if lk.layer == 'active':
                    lk.layer = 'archive'
                    lk.idle = 0
                    changed = True
        if changed:
            self.ev.append(f'  [瘦身-剪枝] 休眠/归档层超出的边降为 archive (每节点保留 Top-{self.P["top_k_edges"]})')

    # ---------- 瘦身：休眠簇归纳压缩（把沉睡的相似叶子合并成抽象节点） ----------
    def compress_dormant(self):
        """归纳压缩：dormant/archive 层里特征相似的叶子 -> 合并为一个抽象节点"""
        pool = [n for n in self.nodes if n.layer in ('dormant', 'archive') and not n.abstract]
        merged_any = False
        used = set()
        for i in range(len(pool)):
            if id(pool[i]) in used:
                continue
            for j in range(i + 1, len(pool)):
                if id(pool[j]) in used:
                    continue
                a, b = pool[i], pool[j]
                if jac(a.feats, b.feats) >= self.P['compress_jac']:
                    # 合并：并集特征 -> 抽象节点，证据取均值
                    merged_feats = a.feats | b.feats
                    ev = (a.evidence + b.evidence) / 2.0
                    m = self.add_node(merged_feats, abstract=True, trial=False, evidence=ev)
                    m.layer = 'dormant'
                    m.idle = 0
                    # 转移链接：两个旧节点的边合并到新节点（强度取最大）
                    for old in (a, b):
                        for key, lk in list(self.links.items()):
                            if old.id in key:
                                other = key[0] if key[1] == old.id else key[1]
                                if other != m.id and self.by_id(other):
                                    nl = self.link(m.id, other)
                                    nl.strength = max(nl.strength, lk.strength)
                                    nl.contrib = max(nl.contrib, lk.contrib)
                                del self.links[key]
                    # 删除旧节点
                    self.nodes.remove(a)
                    self.nodes.remove(b)
                    used.add(id(a))
                    used.add(id(b))
                    self.ev.append(f'  [瘦身-压缩] 相似叶子 {sorted(a.feats)} + {sorted(b.feats)} -> 抽象#{m.id[:8]}{sorted(merged_feats)}')
                    merged_any = True
                    break
        return merged_any

    # ---------- 导出（对齐 demo_cluster.json 存储格式，新增 layer/idle） ----------
    def export(self, path):
        nodes_out, edges_out = [], []
        for n in self.nodes:
            nodes_out.append({
                "id": n.id,
                "name": n.name(),
                "type": "abstract" if n.abstract else "leaf",
                "content": "自适应演化节点",
                "source": "节点整合" if n.abstract else "对话输入",
                "tags": sorted(n.feats),
                "confidence": 0.8,
                "weight": 0.5,
                "usage_count": n.usage_count,
                "last_active": n.last_active,
                "status": "active" if n.layer == 'active' else n.layer,
                "cluster_id": None,
                "feats": sorted(n.feats),
                "evidence": round(n.evidence, 2),
                "trial": n.trial,
                "abstract": n.abstract,
                "layer": n.layer,
                "idle": n.idle,
            })
        for (a, b), lk in self.links.items():
            if lk.dead:
                continue
            edges_out.append({
                "id": f"E-{uuid.uuid4().hex[:8].upper()}",
                "source_id": a,
                "target_id": b,
                "relation": "联动" if lk.state == 'strong' else "关联",
                "strength": round(min(lk.strength, 1.0), 3),
                "state": lk.state,
                "contrib": round(lk.contrib, 3),
                "layer": lk.layer,
                "created_at": now_str(),
            })
        data = {
            "meta": {
                "version": "1.4.0",
                "updated_at": now_str(),
                "node_count": len(nodes_out),
                "edge_count": len(edges_out),
                "source": "lifecycle(1.4 三层记忆版)",
            },
            "nodes": nodes_out,
            "edges": edges_out,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return data

    def dump(self):
        print('节点:')
        for n in self.nodes:
            print(f'  #{n.id[:8]} {sorted(n.feats)} '
                  f'{"抽象" if n.abstract else "普通"} '
                  f'{"转正" if not n.trial else "试错"} '
                  f'{n.layer:<7} ev={n.evidence:.1f} 用{n.usage_count} 闲置{n.idle}')
        print('孤儿桶剩余:', [sorted(o) for o in self.orphans])
        print('链接(强度/贡献/状态/层):')
        for k, lk in sorted(self.links.items()):
            print(f'  {k}: {lk.strength:5.2f}/{lk.contrib:4.2f}/{lk.state}/{lk.layer}')


# ================= 演示剧情（1.4：加入空窗期/回归/归档/压缩/遗忘） =================
STORY = [
        # 阶段1：直播话题出生
        ("露露喜欢看直播", ["直播"]),
        ("在直播间听歌", ["直播", "唱歌"]),
        ("关注了好多主播", ["直播", "主播"]),
        # 阶段2：画图话题出生
        ("喜欢画图展示想法", ["画图"]),
        ("想学点绘画技巧", ["画图", "绘画"]),
        ("画图好有意思", ["画图", "绘画"]),
        ("画画是日常", ["画图", "绘画"]),
        # 阶段3：直播+画图 混合共现 -> 链接积累/突破 -> 整合抽象
        ("直播完随手画两笔", ["直播", "唱歌", "画图", "绘画"]),
        ("边看直播边画图", ["直播", "主播", "画图", "绘画"]),
        ("直播和画图都喜欢", ["直播", "唱歌", "画图", "绘画"]),
        # 阶段4：框架话题出生
        ("在聊框架机制", ["框架"]),
        ("研究语义聚类", ["框架", "聚类"]),
        ("讨论注意力机制", ["框架", "注意力"]),
        ("框架机制有意思", ["框架", "聚类"]),
        # 阶段5：混合共现
        ("直播的框架很新奇", ["直播", "唱歌", "框架", "聚类"]),
        ("画图和框架都聊过", ["画图", "绘画", "框架", "聚类"]),
    ]


def demo():
    g = LifecycleGraph()
    for text, tags in STORY:
        g.feed(text, tags)

    print("=== 阶段A：正常对话期（节点出生/突破/整合） ===")
    print(f"t={g.t}  节点{len(g.nodes)} 链接{len(g.links)}")

    print("\n=== 阶段B：空窗期 40 轮（直播/画图应开始沉睡，不再衰减） ===")
    g.idle_steps(40)
    print(f"t={g.t}  节点{len(g.nodes)} 链接{len(g.links)}")

    print("\n=== 阶段C：回归「直播」话题（沉睡节点/链接应被唤醒，满血复活） ===")
    g.feed("又想起来看直播了", ["直播", "主播"])
    g.feed("看直播放松一下", ["直播", "唱歌"])
    g.feed("直播完又画了两笔", ["直播", "画图", "绘画"])

    print("\n=== 阶段D：再空窗 70 轮（沉睡 -> 部分归档；不删除） ===")
    g.idle_steps(70)
    print(f"t={g.t}  节点{len(g.nodes)} 链接{len(g.links)}")

    print("\n=== 阶段E：归纳压缩（休眠/归档相似叶子合并成抽象节点） ===")
    g.compress_dormant()
    print(f"压缩后  节点{len(g.nodes)} 链接{len(g.links)}")

    print("\n=== 阶段F：高强度刺激捞回归档节点 ===")
    g.feed("框架注意力和聚类都是老话题了", ["框架", "注意力", "聚类"])

    print("\n=== 阶段G：超长空窗 130 轮（证据极低的归档项被真遗忘兜底，图有下界） ===")
    g.idle_steps(130)
    print(f"t={g.t}  节点{len(g.nodes)} 链接{len(g.links)}")

    print("\n=== 事件日志（节选） ===")
    # 只打印关键事件，避免刷屏
    for e in g.ev:
        if any(k in e for k in ("沉睡", "唤醒", "休眠", "归档", "遗忘", "压缩", "剪枝", "重生", "复活")):
            print(e)

    print("\n=== 最终图 ===")
    g.dump()
    g.export("demo_lifecycle.json")
    print("\n已导出 demo_lifecycle.json (1.4 三层记忆版)")


if __name__ == "__main__":
    demo()
