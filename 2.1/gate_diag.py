# -*- coding: utf-8 -*-
"""把嘴的关卡逐道数开（gate_diag.py）——不再猜，看每一关淘汰多少句。

口径（2026-10-18）：
  * 默认走**真实说话路径**：respond_pool → pick_talk_pool（经验节点优先）→ 最多 8 个话头
  * `--raw` 才是旧口径（拿原始响应池当话头）——§38.3 的「过关 0」就是它量出来的
  * 计数与最终结果都以 mouth.speak 的实际规则为准：分侧门槛（她/人类）+ 自己说的优先

五道关：①最近说过 ②分不出词 ③没撞概念词 ④没碰上 must（前 3 个概念词）⑤分数不够
最后一行「她会说的」直接调用 speak（临时清空防复读记忆，不写盘）。

用法：
  python gate_diag.py                 # 真实路径（默认）
  python gate_diag.py --raw           # 旧口径：原始响应池
  python gate_diag.py 吉他 钢琴 深海   # 只看指定刺激
"""
import argparse
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402


def _threshold(m, text):
    """与 mouth.speak 一致：她那一侧用 own_min_score，人类那一侧用 min_score。"""
    return m.min_score if text in getattr(m, "_human", set()) else \
        getattr(m, "own_min_score", m.min_score)


def diagnose(m, eye, items):
    terms = m._query_terms(items, 8, 10)
    query = " ".join(terms)
    weights = {}
    for gr, ew in (eye.expand(query) if eye.mode == "graph"
                   else [(x, 1.0) for x in eye.grams(query)]):
        weights[gr] = max(weights.get(gr, 0.0), eye.idf(gr) * ew)
    terms_set = set(terms)
    must = terms[:3]
    base = {"①历史": 0, "②无词": 0, "③未撞概念词": 0, "④未碰must": 0, "⑤分数不够": 0}

    cand = []
    for text, weight in m.lines:
        grams = eye.grams(text)
        if m._hash(text) in m._history:
            base["①历史"] += 1
            continue
        if not grams:
            base["②无词"] += 1
            continue
        mass = hit = 0.0
        exact = 0
        for gr in grams:
            w = eye.idf(gr)
            mass += w
            if gr in weights:
                hit += min(w, weights[gr])
            if gr in terms_set:
                exact += 1
        if mass <= 0 or exact < m.min_direct:
            base["③未撞概念词"] += 1
            continue
        cand.append((text, (hit / mass) * weight))

    # 第一趟（带 must）——门槛按"谁说的"分侧，与 speak 一致
    pass1 = []
    for text, s in cand:
        if must and not any(x in text for x in must):
            base["④未碰must"] += 1
            continue
        if s < _threshold(m, text):
            base["⑤分数不够"] += 1
            continue
        pass1.append((s, text))
    pass2 = sorted(((s, t) for t, s in cand if s >= _threshold(m, t)), reverse=True)
    second = (not pass1) and bool(pass2)
    passed = pass1 if pass1 else list(pass2)
    base["过关"] = len(passed)
    return {"terms": terms, "base": base, "passed": sorted(passed, reverse=True)[:5],
            "second_pass": second}


def actual_say(m, items):
    """直接调用 speak 拿真实结果；临时清空防复读记忆且不写 mouth_history。"""
    old_remember, old_hist = m._remember, list(m._history)
    m._remember = lambda text: None
    m._history = []
    try:
        return m.speak(items)
    finally:
        m._remember, m._history = old_remember, old_hist


def main():
    ap = argparse.ArgumentParser(description="嘴的关卡诊断（默认走真实说话路径）")
    ap.add_argument("--raw", action="store_true", help="旧口径：用原始响应池当话头")
    ap.add_argument("stimuli", nargs="*", default=None, help="默认 吉他 钢琴 深海")
    args = ap.parse_args()
    stimuli = args.stimuli or ["吉他", "钢琴", "深海"]

    g = run_v21.load_or_build_graph()
    m = talk._MOUTH
    eye = g.eye
    mode = "原始响应池（旧口径）" if args.raw else "真实说话路径（pick_talk_pool）"
    print(f"句库 {len(m.lines)} 句｜门槛 {m.own_min_score}(她) / {m.min_score}(人类)"
          f"｜口径：{mode}\n")

    for stim in stimuli:
        pool = g.respond_pool(stim)
        order = [i for i, _ in sorted(pool.items(), key=lambda kv: -kv[1])]
        if args.raw:
            items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in order]
        else:
            items = run_v21.pick_talk_pool(order, g.nodes, g)
        exp = sum(1 for i, _ in items
                  if g.nodes.get(i, {}).get("source") in tuple(config.GAP_SOURCES))
        head = "、".join(n[:10] for _i, n in items[:3])
        d = diagnose(m, eye, items)
        print(f"「{stim}」原始池 {len(pool)}｜话头 {len(items)}（经验 {exp}）｜前 3：{head}")
        print(f"   概念词 {d['terms'][:6]}")
        print("   " + "｜".join(f"{k} {v}" for k, v in d["base"].items()))
        if d["second_pass"]:
            print("   （第一趟没挑出来，实际走的是第二趟：放宽 must）")
        got = actual_say(m, items)
        if got:
            print(f"   → {got['score']:.2f} {got['said'][:44]}  [{got['evidence']}]")
        else:
            print("   → 一句都挑不出来")


if __name__ == "__main__":
    main()
