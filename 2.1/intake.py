# -*- coding: utf-8 -*-
"""她的摄入宽度（intake.py）—— 她自己决定每轮接受多少，并且知道自己错过了什么。

三条都是她的状态驱动，不是我的常量：
  1. 宽度自调：还有一大堆没读过 → 带宽 ×1.5（上限 64）；几乎没有新的 → ×0.8（下限 12）。
  2. 滚雪球：读到的知识句里带出的新词，成为**下一轮她自己的刺激**——不是我给清单，是她往外走。
  3. 她知道自己错过了什么：每轮自感"候选 N、未触及 M"（M = 全部知识里还没碰过的）。

用法：python intake.py --rounds 8
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
BIRTH = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
GROWTH = 0.02
MIN_B, MAX_B, FRONTIER_MAX = 12, 512, 400
STATE, HIST = "intake_state.json", "reading_history.json"


def load(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return d


def save(p, o):
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)


def index(g):
    w2k = {}
    for nid, x in g.nodes.items():
        if x.get("source") != WORLD:
            continue
        for w in set(g.eye.grams(x.get("name") or "")):
            w = w.strip()
            if 2 <= len(w) <= 6:
                w2k.setdefault(w, []).append(nid)
    return w2k


def intake(g, stim, w2k, total_kids):
    st = load(STATE, {"budget": MIN_B, "rounds": 0, "frontier": []})
    hist = load(HIST, {"recent": []})
    recent = set(hist.get("recent", [])[-6000:])
    seeds = list(dict.fromkeys(list(stim) + list(st.get("frontier", []))))[:500]
    cand = []
    for s in seeds:
        for w in set(g.eye.grams(str(s)[:24])):
            w = w.strip()
            if 2 <= len(w) <= 6 and w in w2k:
                cand += w2k[w]
    cand = list(dict.fromkeys(cand))
    novel = [k for k in cand if k not in recent]
    if len(novel) > st["budget"] * 2:
        st["budget"] = min(MAX_B, int(round(st["budget"] * 1.5)))
    elif len(novel) < st["budget"] // 2:
        st["budget"] = max(MIN_B, int(round(st["budget"] * 0.8)))
    picked, n, woke, words = novel[:st["budget"]], 0, 0, []
    for kid in picked:
        x = g.nodes.get(kid)
        if x is None:
            continue
        x["usage_count"] = int(x.get("usage_count", 0)) + 1
        # **读不加权**（v2.9.1）：读只负责"保命"和唤醒，不动 importance。
        # 原因：轮末一次读 512 条会把 importance 同时抬一片，等于每轮往她的激活池泼水——
        # 实测她的话从「我想要个吉他帅哥」退化成「一个一个来」。读和说不能共用一个池子。
        if x.get("status") == "dormant":
            x["status"] = "active"
            x.pop("dormant_since", None)
            woke += 1
        n += 1
        words += [w.strip() for w in g.eye.grams(x.get("name") or "") if 2 <= len(w.strip()) <= 6]
    fr = [w for w in dict.fromkeys(words) if w in w2k]          # 滚雪球：下一轮的刺激
    st["frontier"] = list(dict.fromkeys(list(st.get("frontier", [])) + fr))[-FRONTIER_MAX:]
    st["rounds"] += 1
    save(STATE, st)
    save(HIST, {"recent": (hist.get("recent", []) + picked)[-9000:]})
    missed = max(0, total_kids - len(recent) - n)
    print(f"  第{st['rounds']}轮｜种子 {len(seeds)}｜候选 {len(cand)}｜没读过 {len(novel)}"
          f"｜带宽 {st['budget']}｜读 {n}｜唤醒 {woke}｜雪球 {len(st['frontier'])}｜未触及 {missed}")
    try:
        import selfsense
        selfsense.record("reading", f"这轮碰了 {n} 条事（带宽 {st['budget']}，"
                                    f"唤醒 {woke}），外面还有 {missed} 条我没碰过")
    except Exception:                                 # noqa: BLE001
        pass
    return n, woke, st["budget"]


def main():
    g = run_v21.load_or_build_graph()
    w2k = index(g)
    kids = [x for x in g.nodes.values() if x.get("source") == WORLD]
    print(f"知识 {len(kids)} 条（醒着 {sum(1 for x in kids if x.get('status') != 'dormant')}）"
          f"｜带宽 {load(STATE, {}).get('budget', MIN_B)}")
    rounds = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 0
    stim = []
    for fn in ("curious_list.txt", "gap_log.json"):
        p = os.path.join(HERE, fn)
        if os.path.exists(p):
            stim += (list(load(p, {}).keys()) if fn.endswith(".json")
                     else [x.strip() for x in open(p, encoding="utf-8") if x.strip()])
    life = [x for x in (y.get("name") or "" for y in g.nodes.values() if y.get("source") == "对话")]
    stim += [s for s in life[::max(1, len(life) // 40)][:40] if s]
    stim = list(dict.fromkeys(s for s in stim if 1 < len(s) <= 12))[:60]
    for _ in range(rounds):
        intake(g, stim, w2k, len(kids))
        if hasattr(g, "rebuild_index"):
            g.rebuild_index()
        g.save()
        g = run_v21.load_or_build_graph()
        w2k = index(g)
        kids = [x for x in g.nodes.values() if x.get("source") == WORLD]
    act = sum(1 for x in kids if x.get("status") != "dormant")
    print(f"\n结束：知识 {len(kids)}（醒着 {act}）｜带宽 {load(STATE, {}).get('budget')}")


if __name__ == "__main__":
    main()
