# -*- coding: utf-8 -*-
"""
自适应机制 · 节点产生 + 链接生命周期（文本化整合版）
========================================================
把「自适应机制_联动模拟.py」的图演化引擎移植进当前框架，
输入从抽象特征集合升级为「文本 + 标签」，输出对齐
demo_cluster.json 的存储格式，可直接接 语义聚类 / 激活扩散 / 注意力 / 遗忘 / 面板。

节点层：出生(孤儿聚类开坑) / 伪孤儿回流 / 整合(抽象节点) / 分裂 / 试错期转正·剪枝
链接层：积累(共现) / 突破(soft->strong) / 衰退 / 断开(->broken) / 待唤醒 / 共现重生
跨层联动：分裂转移链接、整合天生强链接、剪枝清死链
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
    """链接：积累 -> 突破 -> 衰退 -> 断开 -> 待唤醒/重生"""

    def __init__(self, pair, P):
        self.pair = pair
        self.P = P
        self.strength = 0.0
        self.contrib = 0.0
        self.state = 'soft'            # soft / strong / broken
        self.revive_cnt = 0
        self.wake_cnt = 0
        self.last_wake = -999

    def tick(self, t, ev):
        decay = self.P['base_decay'] / (1.0 + self.contrib * self.P['decay_buff'])
        self.strength -= decay
        if self.state == 'strong' and self.strength < self.P['drop_threshold']:
            self.state = 'broken'
            ev.append(f'  [链接-断开] {self.pair} 强度{self.strength:.2f} -> broken')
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
    """概念节点：整合/分裂/出生三种来源，带试错期"""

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

    def name(self):
        return "+".join(sorted(self.feats)) if not self.abstract else "抽象:" + "+".join(sorted(self.feats))


class LifecycleGraph:
    """文本化图演化引擎：feed(text, tags) -> 节点/链接自动演化 -> export() 对齐存储格式"""

    def __init__(self, P=None):
        self.P = P or dict(
            act_threshold=0.4,           # 激活匹配阈值(Jaccard)
            pseudo_orphan_cov=0.5,       # 伪孤儿覆盖率 -> 回流
            orphan_cluster_jac=0.3,      # 孤儿聚类相似度
            orphan_cluster_min=2,        # 簇内输入 >= 此值才开坑
            spawn_batch=4,               # 孤儿桶攒够多少个触发聚类
            break_threshold=3.0,         # 突破阈值
            drop_threshold=2.0,          # 断开阈值
            strong_gain=1.2,             # 强链接共现放大
            base_decay=0.12,             # 基础衰减率(文本场景更慢)
            decay_buff=0.2,
            wake_cooldown=3,
            wake_limit=3,
            revive_coact=3,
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
        for n in self.nodes:
            n.age += 1
        self.ev.append(f"[输入#{self.t}] {text} 特征={sorted(inp)}")

        act = [(n, jac(n.feats, inp)) for n in self.nodes if jac(n.feats, inp) >= self.P['act_threshold']]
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
                        self.link(n.id, m.id).single(self.t, self.ev)
        # 全图衰退
        for lk in self.links.values():
            lk.tick(self.t, self.ev)
        # 试错期结算
        self._settle_trials()
        # 记录使用
        for n, _ in act:
            n.usage_count += 1
            n.last_active = now_str()

    # ---------- 孤儿：伪孤儿回流 + 真孤儿开坑 ----------
    def handle_orphan(self, inp, text):
        covs = [(n, len(inp & n.feats) / len(inp)) for n in self.nodes]
        if covs:
            best, bc = max(covs, key=lambda x: x[1])
            if bc >= self.P['pseudo_orphan_cov']:
                best.evidence += 0.5
                best.history.append(inp)
                self.ev.append(f'  [伪孤儿-回流] {sorted(inp)} 被#{best.id}{sorted(best.feats)}覆盖{bc:.2f} -> 喂给#{best.id}')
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
            self.ev.append(f'  [节点-出生] 孤儿簇{sorted(n.feats)} 出现{len(cl)}次 -> #{n.id} 试错期')

    # ---------- 激活处理：整合 / 分裂 ----------
    def _activate(self, act, inp, text):
        best = max(act, key=lambda x: x[1])[0]
        ids = [n.id for n, _ in act]
        for n, _ in act:
            n.evidence += 1.0
            n.history.append(inp)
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
                self.ev.append(f'  [节点-整合] {tuple(sorted(ids))} -> 抽象#{m.id}{sorted(merged)}')
                for n, _ in act:
                    lk = self.link(m.id, n.id)
                    lk.strength = max(lk.strength, 5.0)
                    lk.state = 'strong'
                    lk.contrib = 1.0
                    self.ev.append(f'    [联动] 抽象#{m.id} 与 #{n.id} 天生强链接')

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
                    self.ev.append(f'  [节点-分裂] #{best.id} 覆盖{len(best.feats & union)}/{len(union)} -> '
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
                    self.ev.append(f'    [联动] 双子#{n1.id}-#{n2.id} 软链接(3.0)')

    # ---------- 试错期结算 ----------
    def _settle_trials(self):
        for n in list(self.nodes):
            if n.trial and n.age >= self.P['trial_age']:
                if n.evidence < self.P['trial_evidence']:
                    self.nodes.remove(n)
                    for k in [k for k in self.links if n.id in k]:
                        del self.links[k]
                    self.ev.append(f'  [节点-剪枝] #{n.id} 证据不足({n.evidence:.1f}) -> 移除，链接一并清掉')
                else:
                    n.trial = False
                    self.ev.append(f'  [节点-转正] #{n.id} 证据充足({n.evidence:.1f}) -> 转正')

    # ---------- 导出（对齐 demo_cluster.json 存储格式） ----------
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
                "status": "active",
                "cluster_id": None,
                "feats": sorted(n.feats),
                "evidence": round(n.evidence, 2),
                "trial": n.trial,
                "abstract": n.abstract,
            })
        for (a, b), lk in self.links.items():
            if lk.strength <= 0.01 and lk.state == 'soft':
                continue
            edges_out.append({
                "id": f"E-{uuid.uuid4().hex[:8].upper()}",
                "source_id": a,
                "target_id": b,
                "relation": "联动" if lk.state == 'strong' else "关联",
                "strength": round(min(lk.strength, 1.0), 3),
                "state": lk.state,
                "contrib": round(lk.contrib, 3),
                "created_at": now_str(),
            })
        data = {
            "meta": {
                "version": "0.2.0",
                "updated_at": now_str(),
                "node_count": len(nodes_out),
                "edge_count": len(edges_out),
                "source": "lifecycle(自适应整合版)",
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
                  f'{"转正" if not n.trial else "试错"} ev={n.evidence:.1f} 用{n.usage_count}')
        print('孤儿桶剩余:', [sorted(o) for o in self.orphans])
        print('链接(强度/贡献/状态):')
        for k, lk in sorted(self.links.items()):
            if lk.strength > 0.01 or lk.state != 'soft':
                print(f'  {k}: {lk.strength:5.2f}/{lk.contrib:4.2f}/{lk.state}')


# ================= 演示剧情（文本化） =================
STORY = [
        # 阶段1：直播话题出生（3次 -> 触发开坑）
        ("露露喜欢看直播", ["直播"]),
        ("在直播间听歌", ["直播", "唱歌"]),
        ("关注了好多主播", ["直播", "主播"]),
        # 阶段2：画图话题出生（攒满桶 -> 画图节点出生）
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
        # 阶段5：混合共现（直播+框架 / 画图+框架）
        ("直播的框架很新奇", ["直播", "唱歌", "框架", "聚类"]),
        ("画图和框架都聊过", ["画图", "绘画", "框架", "聚类"]),
        # 阶段6：低频单话题 -> 衰退
        ("又看直播了", ["直播", "唱歌"]),
        ("画图很少提了", ["画图", "绘画"]),
    ]


def demo():
    g = LifecycleGraph()
    for text, tags in STORY:
        g.feed(text, tags)

    print("=== 事件日志 ===")
    for e in g.ev:
        print(e)
    print("\n=== 最终图 ===")
    g.dump()
    g.export("demo_lifecycle.json")
    print("\n已导出 demo_lifecycle.json (对齐存储格式，可接聚类/传播/注意力/遗忘/面板)")


if __name__ == "__main__":
    demo()
