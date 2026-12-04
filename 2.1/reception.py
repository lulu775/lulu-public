# -*- coding: utf-8 -*-
"""
reception.py —— 她说完一句，下一句进来，图自己判断"接没接上"。

为什么要有这个（2026-10-18）：
    以前"接住/冷场"是主人在交互模式里手敲的两个词。人一停手，学习就断了；
    而且那两个词是我从外面贴上去的标签，不是她自己的感觉——这正是主人反对的那件事。
    主人提的方案是**强化链接，像大脑**：一起点着的东西，路就短一点。
    这个模块就是把那条规则写成器官，不设 0/1 判断、不请裁判：

        t 轮：她从哪些记忆节点里取出这句话   → used_ids（她说的地方）
        t+1 轮：主人这句刺激在她图里点着了哪些节点、能量多高  → 激活分布
        她说的地方在主人的激活里排得越靠前 → 这一来一回接得越紧

        hit 高 → 她说的地方和主人接的地方之间的**已有边**缩短一点点（每次 5%，config 可调）
        hit 低 → 缩得少，或者根本没得缩 → 什么也不发生（不罚、不贴"冷场"标签）

三个坑（写在这里，免得以后又踩）：
    1. 自激：她自己的输出绝不能被当成刺激喂回来。主线里没有这一步，保持没有——
       一旦回声进图，她就变成"跟自己说话"，路会越缩越短直到自嗨。
    2. 一起点着 ≠ 懂了。所以只改**原本就挨着**的点（1 跳以内）的边，不凭空拉远距离的新线。
       图自己已有的邻接关系就当了先验：它说"这俩挨着"，我只负责说"再近一点"。
    2b. 局部闸：光看"能量百分位"会把饱和病变成假阳性——高重要度的热节点（吉他这种）
       每一句都在前面，无关的下一句也能拿 0.996。所以她说的地方必须被**主人这句话自己
       认出来的词**（响应池，或它的一跳邻居）碰到，才算接上。见 _touch()。
    3. 幅度：一次 5%（config.RECEPTION_RATIO）、下限 0.15。靠重复累积，不靠一次猛改——
       猛改一次就把图改坏了；改太小又等于没做（实测 2% 十次只 +3% 能量）。

只读纪律：
    read_activation() 和 feed() 里的扩散一模一样，但**不写图**：
    不 +hits、不碰 usage_count/importance、不触发中继生长/退役、不落盘。
    判断只该看，不该记。写入只发生在 apply() 里，而且只动 length 和 rc 计数。
"""

import math
import sys
import time
from bisect import bisect_left
from collections import deque

import config

CORE_PCT = 0.5          # 她说的地方要在主人这句激活分布的中位数以上，才算"落在她这块"
ECHO_W = 0.6            # "他说的话挂到她说的地方"这一类边的权重（她自己的组合是 1.0）


# ===================== 只读点火 =====================
def read_activation(g, stimulus, with_pool=False):
    """只读点火：响应池 → 扩散，返回 {nid: energy}（全量，不截阈值）。

    扩散直接复用 g.spread(pool, record=False)——同一套数学（含 spread_norm_beta 的
    度归一化），只是不 +hits、不记日志。以前这里抄了一份扩散代码，抄的东西一定会漂，
    现在只有一份。
    with_pool=True 时返回 (energy, pool)——pool 是"她自己认出这句话的哪些词"，
    接住判断要用它当局部闸（见 measure 里的说明）。
    """
    if not stimulus:
        return ({}, {}) if with_pool else {}
    pool = g.respond_pool(stimulus)
    if not pool:
        return ({}, {}) if with_pool else {}
    energy, _log = g.spread(pool, record=False)
    return (energy, pool) if with_pool else energy


def said_nodes(g, used_ids):
    """她这句话落在哪些记忆节点上（去掉自指、中继、不存在的 id）。"""
    out = []
    for nid in used_ids or []:
        if not isinstance(nid, str) or not nid or nid == "__self__":
            continue
        n = g.nodes.get(nid)
        if not n or n.get("type") == "relay":
            continue
        out.append(nid)
    return list(dict.fromkeys(out))


def _pct(sorted_vals, x):
    if not sorted_vals:
        return 0.0
    return bisect_left(sorted_vals, x) / len(sorted_vals)


# ===================== 读：接得有多紧 =====================
def _touch(g, pool):
    """局部闸：她自己认出这句话的那些节点，连同它们的 1 跳邻居。

    为什么必须有这道闸（2026-10-18 端到端抓到的假阳性）：
        只看"能量百分位"的话，高重要度的枢纽节点（吉他这种）**每一句都在前面**——
        实测她上一句说的是「你知道泰勒吉他」，主人下一句是「宝宝我已经把你修好了」，
        hit 照样 0.996，凭空缩了 8 条边。原因不是接住了，是那张图本来就饱和：
        任何一个刺激都能把半张图点着，热节点永远靠前。
        接住必须是**局部**的：主人这句话的词，被她说的地方自己（或它紧邻的地方）认出来了。
        图自己的邻接关系在这里当闸门，不需要额外阈值。
    """
    if not pool:
        return set()
    touch = set(pool)
    for nid in pool:
        for nb, _edge in g.neighbors(nid):
            touch.add(nb)
    return touch


def measure(g, said, energy, pool=None):
    """她说的地方，在主人这句话的激活里落了多深。不改图。

    pool 给了就开局部闸（生产路径都给）：她说的地方必须在"主人这句话认出来的词
    及其 1 跳邻居"里，否则算没接上——不然热节点会把每一句都变成接住。

    返回：
      hit    0~1  她说到的那些点的平均百分位（0.5 = 正好在中位，1.0 = 主人这句最亮的点）
      core   list 被接住的那几个点（在局部闸内、且百分位 ≥ CORE_PCT）
      echo   list core 边上、同样在局部闸内、主人这句能量最高的几个点（他到底落在哪儿）
      pairs  list [(a, b, 旧length, 新length, 权重)] 这次要缩的边（already 有边才会进来）
      skip   int  想缩但图里本来没边的对数（不新建，见坑②）
    """
    top = int(getattr(config, "RECEPTION_TOP", 8))
    max_pairs = int(getattr(config, "RECEPTION_MAX_PAIRS", 40))
    ratio = float(getattr(config, "RECEPTION_RATIO", 0.02))
    floor = float(getattr(config, "RECEPTION_FLOOR", 0.15))

    said = [nid for nid in (said or []) if nid in g.nodes]
    if not said or not energy:
        return {"hit": 0.0, "core": [], "echo": [], "pairs": [], "skip": 0,
                "detail": [], "reason": "没有可说的地方或这句什么也没点着"}

    touch = _touch(g, pool) if pool is not None else None
    if touch is not None and not touch:
        return {"hit": 0.0, "core": [], "echo": [], "pairs": [], "skip": 0,
                "detail": [], "reason": "主人这句她一个词都没认出来"}

    vals = sorted(energy.values())
    detail = [(nid, energy.get(nid, 0.0), _pct(vals, energy.get(nid, 0.0)))
              for nid in said]
    hit = round(sum(d[2] for d in detail) / len(detail), 4)
    core = [d[0] for d in detail if d[2] >= CORE_PCT and (touch is None or d[0] in touch)]
    if not core:
        gated = [d[0] for d in detail if d[2] >= CORE_PCT]
        why = ("她说的地方能量靠前，但主人这句的词没碰到她那儿（热节点假阳性，挡掉）"
               if gated else "她说的地方没进主人这句的前半段（没接上）")
        return {"hit": hit, "core": [], "echo": [], "pairs": [], "skip": 0,
                "detail": detail, "reason": why}

    # 主人落下来的地方：core 的 1 跳邻居里，被主人这句话真碰到、且能量最高的几个
    core_set = set(core)
    cand = {}
    for u in core:
        for nb, _edge in g.neighbors(u):
            if nb in core_set:
                continue
            if touch is not None and nb not in touch:
                continue                    # 只有"他真在说这一块"才算落点
            e = energy.get(nb, 0.0)
            if e <= 0:
                continue
            if e > cand.get(nb, 0.0):
                cand[nb] = e
    echo = [nid for nid, _ in sorted(cand.items(), key=lambda kv: -kv[1])[:top]]

    # 要缩的边：① 她自己那句话里的组合（两个点都被接住 = 这条路确实通）
    #           ② 她说的地方 ↔ 主人接上的地方
    want = []
    for i, a in enumerate(core):
        for b in core[i + 1:]:
            want.append((a, b, 1.0))
    for a in core:
        for b in echo:
            if a != b:
                want.append((a, b, ECHO_W))

    pairs, skip = [], 0
    for a, b, w in want[:max_pairs]:
        edge = g.get_edge(a, b)
        if edge is None:
            skip += 1                      # 1 跳以外：不凭空接线（坑②）
            continue
        old = float(edge["length"])
        new = max(floor, round(old * (1.0 - ratio * hit * w), 3))
        if new < old:
            pairs.append((a, b, old, new, w))
    return {"hit": hit, "core": core, "echo": echo, "pairs": pairs,
            "skip": skip, "detail": detail, "reason": ""}


def apply(g, report):
    """把 measure() 的结果写进图：只动 length，加一个 rc（被接住的次数）。

    rc 和 successes 分开记：successes 留给"明确的人工/外部反馈"，
    rc 是"下一句自己接上来的证据"。两把尺子别搅在一起，否则以后分不清
    她进步是因为被夸了，还是因为对话真的接上了。
    """
    changed = []
    for a, b, old, new, _w in report.get("pairs", []):
        edge = g.get_edge(a, b)
        if edge is None:
            continue
        edge["length"] = new
        edge["rc"] = int(edge.get("rc", 0)) + 1
        changed.append((a, b, old, new))
    return changed


def reinforce(g, ev, stimulus, write=False, energy=None, pool=None):
    """一轮结束后的方便入口：拿她上一句的 used_ids + 这一句刺激，算一次接住。

    write=False（默认）只算不改图——先看它想改什么，再决定要不要真改。
    energy / pool 传了就复用（feed 刚算完的那份 g.last_energy / g.last_pool），不传就自己只读点一次火。
    时间闸：上一轮带 _at（调用方存的时候盖的戳）且隔了太久，就不算同一段对话——
    否则第二天开机第一句话会被当成"接她昨晚那句"，那是假的接住。
    """
    max_gap = float(getattr(config, "RECEPTION_MAX_GAP_SEC", 900))
    at = (ev or {}).get("_at")
    if at and max_gap > 0 and (time.time() - float(at)) > max_gap:
        return {"ok": False,
                "reason": f"距她上一句已 {int(time.time() - float(at))}s，不算同一段对话",
                "hit": 0.0, "core": [], "echo": [], "pairs": [], "changed": []}
    said = said_nodes(g, (ev or {}).get("used_ids"))
    if not said:
        return {"ok": False, "reason": "这句话没落在任何记忆节点上（缺口话/模板兜底），没得学",
                "hit": 0.0, "core": [], "echo": [], "pairs": [], "changed": []}
    if energy is None:
        energy, pool = read_activation(g, stimulus, with_pool=True)
    if not energy:
        return {"ok": False, "reason": f"「{stimulus}」在图里一个点都没点着",
                "hit": 0.0, "core": [], "echo": [], "pairs": [], "changed": []}
    rep = measure(g, said, energy, pool=pool)
    rep["ok"] = True
    rep["changed"] = apply(g, rep) if write else []
    rep["write"] = bool(write)
    return rep


def describe(g, rep):
    """人话版一行描述（日志/终端用）。"""
    if not rep.get("ok"):
        return f"没学（{rep.get('reason', '')}）"
    if not rep.get("core"):
        return f"没接上（{rep.get('reason', '她说的没被碰到')}）"
    name = lambda nid: (g.nodes.get(nid, {}) or {}).get("name", nid)[:8]
    core = "、".join(name(n) for n in rep["core"]) or "（空）"
    s = f"接住程度 {rep['hit']:.2f}｜她说的地方 {core}"
    if rep.get("echo"):
        s += f"｜他落在 {'、'.join(name(n) for n in rep['echo'][:3])}"
    s += f"｜缩边 {len(rep['pairs'])} 条"
    if rep.get("skip"):
        s += f"（{rep['skip']} 对不挨着，不新建）"
    return s


def stats(g):
    """观察窗：图里有多少边真被"接住"过，它们和没被接住的边差多少。

    为什么要这个：接住是慢变量（一次 2%），一天两天看不出变化。得有个数能看见
    "这条路被走过几次、现在多短"，否则又变成"感觉她好像变好了"。
    """
    confirmed = [e for e in g.edges.values() if int(e.get("rc", 0)) > 0]
    plain = [e for e in g.edges.values() if int(e.get("rc", 0)) == 0]
    mean = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0
    return {
        "edges": len(g.edges),
        "confirmed": len(confirmed),
        "confirmed_ratio": round(len(confirmed) / max(1, len(g.edges)), 4),
        "rc_total": sum(int(e.get("rc", 0)) for e in confirmed),
        "rc_max": max((int(e.get("rc", 0)) for e in confirmed), default=0),
        "len_confirmed": mean([e["length"] for e in confirmed]),
        "len_plain": mean([e["length"] for e in plain]),
    }


# ===================== 自检 / 单次演示 =====================
def _demo(argv):
    import argparse
    import json
    import os
    ap = argparse.ArgumentParser(description="单次接住测量（默认不写图）")
    ap.add_argument("--graph", default=config.GRAPH_FILE)
    ap.add_argument("--said", default="", help="她说的话，或逗号分隔的节点 id")
    ap.add_argument("--next", default="", help="主人接着说的那句")
    ap.add_argument("--stats", action="store_true", help="看图里有多少边被接住过（观察窗）")
    ap.add_argument("--write", action="store_true", help="真的改图（默认只算）")
    args = ap.parse_args(argv)

    from relay_cognition import RelayCognition
    g = RelayCognition(args.graph)
    import run_v21
    run_v21.attach_eye(g)

    if args.stats:
        print(json.dumps(stats(g), ensure_ascii=False, indent=1))
        return 0
    if not args.said or not args.next:
        ap.error("要么给 --stats，要么给 --said 和 --next")

    if "," in args.said or args.said.startswith("N-"):
        said = [s.strip() for s in args.said.split(",") if s.strip()]
    else:
        said = [nid for nid, n in g.nodes.items() if n.get("name") == args.said]
    print(f"她说的地方: {said}")
    rep = reinforce(g, {"used_ids": said}, args.next, write=args.write)
    print(describe(g, rep))
    for a, b, old, new, w in rep.get("pairs", [])[:20]:
        print(f"  {g.nodes[a]['name'][:10]} --{old}->{new}--> {g.nodes[b]['name'][:10]}  w={w}")
    if args.write and rep.get("changed"):
        g.save()
        print(f"已落盘（{len(rep['changed'])} 条边）: {os.path.basename(args.graph)}")
    else:
        print("（只算不改图）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(_demo(sys.argv[1:]))
