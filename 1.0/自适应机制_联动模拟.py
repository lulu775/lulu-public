# -*- coding: utf-8 -*-
"""
自适应机制 · 节点产生 + 链接生命周期 联动模拟
================================================
核心设计：
  1. 节点层（长出概念）
     - 整合：多节点频繁共现 -> 上层沉淀抽象节点（与子节点天生强链接）
     - 分裂：节点管太杂（历史输入覆盖过散）-> 裂成两个子节点
     - 出生：真孤儿反复出现 -> 聚类开新坑（试错期弱耦合）
     - 伪孤儿：输入被现有节点覆盖率够高 -> 回流扩展现有概念，不开新坑
     - 试错期：新节点弱耦合积累证据，够格转正，不够格剪枝
  2. 链接层（建立关系）
     - 积累：软链接，两端共现按频率+贡献加权累加
     - 突破：强度过阈值 -> 强链接（权重放大）
     - 衰退：长期不激活掉血，贡献分高的掉得慢
     - 断开：强链接掉穿阈值 -> broken（待唤醒通道开启）
     - 待唤醒：broken 链接单端触发临时顶起（带冷却防刷），攒够3次正式复活
     - 共现重生：broken 链接重新共现3次也可长回软链接
  3. 跨层联动
     - 分裂时母节点链接按特征相似度转给子节点，双子间建软链接
     - 整合时抽象节点与子节点天生强链接
     - 剪枝节点时连带清掉其链接，不留死链

用法：
  直接运行看默认剧情；改 PARAMS 里参数即可调参。
"""

import random
from collections import defaultdict

# ================= 参数区（调参只改这里） =================
PARAMS = dict(
    seed=7,                      # 随机种子
    act_threshold=0.5,           # 激活匹配阈值（Jaccard）
    pseudo_orphan_cov=0.5,       # 伪孤儿判定：输入被现有节点覆盖率 >= 此值 -> 回流
    orphan_cluster_jac=0.3,      # 孤儿聚类相似度
    orphan_cluster_min=2,        # 簇内输入 >= 此值才配开坑（单例留桶继续等）
    spawn_batch=4,               # 孤儿桶攒够多少个触发一次聚类
    break_threshold=5.0,         # 突破阈值：软链接强度 >= 此值 -> 强链接
    drop_threshold=4.0,          # 断开阈值：强链接强度 < 此值 -> broken
    strong_gain=1.2,             # 强链接共现权重放大倍数
    base_decay=0.35,             # 基础衰减率
    decay_buff=0.2,              # 贡献分对衰减的缓冲系数（越大掉得越慢）
    wake_cooldown=3,             # 待唤醒冷却步数（防刷）
    wake_limit=3,                # 待唤醒攒够几次 -> 正式复活
    revive_coact=3,              # broken 后共现几次 -> 重生
    trial_age=25,                # 试错期时长（步数）
    trial_evidence=5.0,          # 试错期证据阈值：够则转正，不够则剪枝
    split_min_history=6,         # 分裂检查所需最少历史输入数
    split_min_union=4,           # 分裂所需历史输入并集大小
    split_cov_ratio=0.6,         # 分裂判定：节点特征覆盖历史并集比例低于此值 -> 管太杂
    integrate_coact=3,           # 共现几次触发整合
)

# ================= 基础组件 =================
def jac(a, b):
    u = a | b
    return len(a & b) / len(u) if u else 0.0


class Link:
    """链接：积累 -> 突破 -> 衰退 -> 断开 -> 待唤醒/重生"""

    def __init__(self, pair, P):
        self.pair = pair
        self.P = P
        self.strength = 0.0
        self.contrib = 0.0
        self.state = 'soft'            # soft / strong / broken
        self.revive_cnt = 0            # 共现重生计数
        self.wake_cnt = 0              # 待唤醒计数（复活通道）
        self.last_wake = -999          # 上次待唤醒的步数

    def tick(self, t, ev):
        decay = self.P['base_decay'] / (1.0 + self.contrib * self.P['decay_buff'])
        self.strength -= decay
        if self.state == 'strong' and self.strength < self.P['drop_threshold']:
            self.state = 'broken'
            ev.append(f'  [链接-断开] {self.pair} 强度{self.strength:.2f} 贡献{self.contrib:.2f} -> broken')
            self.revive_cnt = self.wake_cnt = 0
        elif self.state == 'soft' and self.strength < 0.0:
            self.strength = 0.0

    def coact(self, t, ev):
        gain = self.P['strong_gain'] if self.state == 'strong' else 1.0
        self.strength += gain
        self.contrib += 0.1
        if self.state == 'soft' and self.strength >= self.P['break_threshold']:
            self.state = 'strong'
            ev.append(f'  [链接-突破] {self.pair} 强度{self.strength:.2f} -> 强链接(权重x{self.P["strong_gain"]})')
        elif self.state == 'broken':
            self.revive_cnt += 1
            self.strength += 1.0
            if self.revive_cnt >= self.P['revive_coact']:
                self.state = 'soft'
                ev.append(f'  [链接-共现重生] {self.pair} 断后共现{self.revive_cnt}次 -> 软链接')
                self.revive_cnt = 0

    def single(self, t, ev):
        if self.state == 'broken' and t - self.last_wake >= self.P['wake_cooldown']:
            self.last_wake = t
            self.wake_cnt += 1
            self.strength = max(self.strength, 0.5)
            if self.wake_cnt >= self.P['wake_limit']:
                self.state = 'soft'
                self.strength = 3.0
                ev.append(f'  [链接-复活] {self.pair} 待唤醒攒够{self.wake_cnt}次 -> 复活回软链接')
                self.wake_cnt = 0
            else:
                ev.append(f'  [链接-待唤醒] {self.pair} 第{self.wake_cnt}次单端触发 -> 顶到0.5')


class Node:
    """概念节点：分裂/整合/出生三种来源，带试错期"""

    def __init__(self, nid, feats, trial=True, evidence=0.0, abstract=False):
        self.id = nid
        self.feats = set(feats)
        self.abstract = abstract
        self.trial = trial
        self.evidence = evidence
        self.age = 0
        self.history = []


class Graph:
    """图：节点 + 链接 + 跨层联动"""

    def __init__(self, P):
        self.P = P
        self.nodes = [Node(i, {f}, trial=False, evidence=10.0)
                      for i, f in enumerate(['a', 'b', 'c'])]
        self.nid = len(self.nodes)
        self.links = {}
        self.orphans = []
        self.co = defaultdict(int)
        self.ev = []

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

    # ---------- 孤儿处理：伪孤儿回流 + 真孤儿聚类开坑 ----------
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
            if len(cl) < self.P['orphan_cluster_min']:      # 单例簇：继续积累，不算反复出现
                self.orphans += cl
                self.ev.append(f'[孤儿-留桶] 簇{sorted(set().union(*cl))} 只出现{len(cl)}次 -> 继续积累')
                continue
            n = Node(self.nid, set().union(*cl), trial=True, evidence=0.0)
            self.nid += 1
            self.nodes.append(n)
            self.ev.append(f'[节点-出生] 孤儿簇{sorted(n.feats)} 出现{len(cl)}次 -> #{n.id} 试错期')

    def handle_orphan(self, inp):
        covs = [(n, len(inp & n.feats) / len(inp)) for n in self.nodes]
        best, bc = max(covs, key=lambda x: x[1])
        if bc >= self.P['pseudo_orphan_cov']:               # 伪孤儿 -> 回流
            best.evidence += 0.5
            best.history.append(set(inp))
            self.ev.append(f'[伪孤儿-回流] {sorted(inp)} 被#{best.id}覆盖{bc:.2f} -> 喂给#{best.id}{sorted(best.feats)}')
        else:                                               # 真孤儿 -> 攒桶
            self.orphans.append(set(inp))
            if len(self.orphans) >= self.P['spawn_batch']:
                self.spawn()

    # ---------- 一步推进 ----------
    def step(self, inp, t):
        for n in self.nodes:
            n.age += 1
        act = [(n, jac(n.feats, inp)) for n in self.nodes if jac(n.feats, inp) >= self.P['act_threshold']]
        if not act:
            self.handle_orphan(inp)
        else:
            best = max(act, key=lambda x: x[1])[0]
            ids = [n.id for n, _ in act]
            for n, _ in act:
                n.evidence += 1.0
                n.history.append(set(inp))
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    self.link(ids[i], ids[j]).coact(t, self.ev)
            # 整合：共现频繁 -> 抽象节点
            self.co[tuple(sorted(ids))] += 1
            if len(ids) >= 2 and self.co[tuple(sorted(ids))] >= self.P['integrate_coact']:
                self.co[tuple(sorted(ids))] = 0
                merged = set()
                for n, _ in act:
                    merged |= n.feats
                if not any(n.abstract and n.feats == merged for n in self.nodes):
                    m = Node(self.nid, merged, trial=True, evidence=10.0, abstract=True)
                    self.nid += 1
                    self.nodes.append(m)
                    self.ev.append(f'[节点-整合] {tuple(sorted(ids))} -> 抽象#{m.id}{sorted(merged)}')
                    for n, _ in act:
                        lk = self.link(m.id, n.id)
                        lk.strength = max(lk.strength, 5.0)
                        lk.state = 'strong'
                        lk.contrib = 1.0
                        self.ev.append(f'  [联动] 抽象#{m.id} 与 #{n.id} 天生强链接')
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
                        n1 = Node(self.nid, c1, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
                        self.nid += 1
                        n2 = Node(self.nid, c2, trial=ev0 < self.P['trial_evidence'], evidence=ev0)
                        self.nid += 1
                        self.nodes += [n1, n2]
                        self.ev.append(f'[节点-分裂] #{best.id} 覆盖{len(best.feats & union)}/{len(union)} -> '
                                       f'#{n1.id}{sorted(c1)} + #{n2.id}{sorted(c2)}')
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
                        self.ev.append(f'  [联动] 双子#{n1.id}-#{n2.id} 软链接(3.0)')
        # 单端激活 -> 待唤醒通道
        for n, _ in act:
            for m in self.nodes:
                if m.id != n.id and m.id not in ids:
                    self.link(n.id, m.id).single(t, self.ev)
        # 全图衰退
        for lk in self.links.values():
            lk.tick(t, self.ev)
        # 试错期结算：转正 / 剪枝（连带清链接）
        for n in list(self.nodes):
            if n.trial and n.age >= self.P['trial_age']:
                if n.evidence < self.P['trial_evidence']:
                    self.nodes.remove(n)
                    for k in [k for k in self.links if n.id in k]:
                        del self.links[k]
                    self.ev.append(f'[节点-剪枝] #{n.id} 证据不足({n.evidence:.1f}) -> 移除，链接一并清掉')
                else:
                    n.trial = False
                    self.ev.append(f'[节点-转正] #{n.id} 证据充足({n.evidence:.1f}) -> 转正')

    # ---------- 输出 ----------
    def dump(self):
        print('节点:')
        for n in self.nodes:
            print(f'  #{n.id} {sorted(n.feats)} '
                  f'{"抽象" if n.abstract else "普通"} '
                  f'{"转正" if not n.trial else "试错"} ev={n.evidence:.1f}')
        print('孤儿桶剩余:', [sorted(o) for o in self.orphans])
        print('链接(强度/贡献/状态):')
        for k, lk in sorted(self.links.items()):
            if lk.strength > 0.01 or lk.state != 'soft':
                print(f'  {k}: {lk.strength:5.2f}/{lk.contrib:4.2f}/{lk.state}')


# ================= 默认剧情（多阶段，可改） =================
def default_scenario(t):
    """返回第 t 步的输入特征集合"""
    if t < 10:
        return {'a', 'b'}                        # 整合 + 链接突破素材
    if t < 18:
        return {'c', f'x{t - 9}'}                # 分裂素材（往 c 灌杂特征）
    if t < 22:
        return {f'z{t - 17}'}                    # 出生素材（真孤儿）
    if t < 40:
        return {['a', 'b', 'c', 'x1', 'x2', 'z1'][t % 6]}   # 单端晾着 -> 衰退
    if t < 55:
        return {'a'} if t % 2 == 0 else {'b'}    # A-B 单端 -> 待唤醒
    return {'a', 'b'}                            # 共现 -> 重生


def main(steps=70, scenario=default_scenario):
    P = PARAMS
    random.seed(P['seed'])
    g = Graph(P)
    for t in range(steps):
        g.step(scenario(t), t)
    print('=== 事件日志 ===')
    for e in g.ev:
        print(e)
    print('\n=== 最终图 ===')
    g.dump()


if __name__ == '__main__':
    main()
