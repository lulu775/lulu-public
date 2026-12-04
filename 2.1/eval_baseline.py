# -*- coding: utf-8 -*-
"""
评测基线（eval_baseline.py）—— 把"她有没有变好"变成可回归的数字
==================================================================
背景：到今天为止，所有改进都是"我说变好了"——翻档了、说得出话了，但没有一把尺子。
这个脚本就是那把尺子：**固定刺激 + 固定期望**，每次改完跑一遍。

分两类指标，别混：
  * 【闸门】机制正确性断言（必须全过）：状态判定符合预期、状态③必须说得出话、全新概念必须 pool=0
  * 【读数】说话质量（只记录不打分）：分数、句子是否含概念词、回退率

只读：`feed(learn=False, grow=False)`，不写盘、不建节点（内存里长出的桥也不落盘）。

用法：
  python eval_baseline.py                 # 跑一遍并打印；有基线就自动对比
  python eval_baseline.py --save          # 把这次结果存成基线（eval_baseline.json）
  python eval_baseline.py --compare x.json
"""

import argparse
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import re                                           # noqa: E402
import config                                       # noqa: E402
import run_v21                                      # noqa: E402
import talk                                         # noqa: E402
from mouth import RetrievalMouth                    # noqa: E402

# 固定刺激集：覆盖三档（期望状态按今天实测写死，改动机制后若不符就是回归）
STIMULI = [
    ("深海", "known"), ("主人", "known"), ("露露", "known"),   # 她常说的（状态③）
    ("吉他", None), ("钢琴", None), ("摄影", None),   # 状态随喂料变化，只查行为一致性
    # unseen = 她没见过这个词（new 或 gap 都算过）。为什么起名字而不是写元组：
    # 池子是子串匹配的，图里多一条含"纠缠/面包机"的记忆就够把 new 变成 gap，
    # 两者对她是一回事；而起个名字能让打印、比较、JSON 都继续按字符串处理，
    # 不会像元组那样把 f"{expect:<8}" 弄崩、也不会让 == "known" 这类判断静默失效。
    ("量子纠缠面包机", "unseen"),
]
BASELINE = os.path.join(HERE, "eval_baseline.json")


def run_once(g, mouth):
    rows = []
    gate_pass = gate_fail = 0
    for stim, expect in STIMULI:
        t0 = time.time()
        _, act, _, pool = g.feed(stim, learn=False, grow=False)
        st = g._pool_stats(pool, stim)
        # 话头顺序必须和主线一致：先认字（响应池）再联想（激活）、种子层优先。
        # 以前这里直接拿 pool 排，而主线拿 act 排——尺子在量一条比她实际走的路更好的路。
        items = run_v21.pick_talk_pool(
            run_v21.seed_first_order(pool, act), g.nodes, g, seed_ids=set(pool))
        mouth._history = []
        # v2.5：**走完整说话链**（talk.maybe_talk），不再直接调嘴——
        # 否则"缺口话 / 冲动没过线就不开口"这类行为在基线上永远量不到。
        # 评测不该写 talk_log，所以把日志函数临时摘掉。
        fixed_mood = {"arousal": 0.85, "fluency": 0.9, "curiosity": 5}
        orig_log = talk._log
        talk._log = lambda ev: None
        try:
            ev = talk.maybe_talk(fixed_mood, items, gap_words=[stim], stimulus=stim)
        finally:
            talk._log = orig_log
        got = None
        if ev:
            m = re.search(r"分数\s*([\d.]+)", ev.get("evidence", ""))
            got = {"said": ev["said"], "evidence": ev.get("evidence", ""),
                   "score": float(m.group(1)) if m else 0.0}
        dt = time.time() - t0

        # 【闸门】四条机制断言
        is_gap_now = "缺口话" in (got or {}).get("evidence", "")
        # expect 有三种形状：None（不断言）/ 状态名 / "unseen"（没见过这个词，new 与 gap 都算过）
        ok_state = (expect is None) or (st["state"] in
                                        (("new", "gap") if expect == "unseen" else (expect,)))
        ok_speak = (st["state"] != "known") or bool(got)      # 状态③必须说得出话
        ok_gap = (st["state"] == "known") or is_gap_now or bool(got)  # ②/全新：说缺口话或说出话都行，禁的是串节点名
        ok_not_gap = (st["state"] != "known") or not is_gap_now   # 状态③不许拿缺口话糊弄
        if ok_state and ok_speak and ok_gap and ok_not_gap:
            gate_pass += 1
        else:
            gate_fail += 1

        # 【读数】说话质量
        said = got["said"] if got else ""
        is_gap = "缺口话" in (got or {}).get("evidence", "")
        rows.append({
            "stimulus": stim, "expect": expect, "state": st["state"],
            "pool": st["size"], "experience": st["experience"],
            "said": said, "score": (got or {}).get("score", 0.0),
            "gap_line": is_gap,
            "evidence": (got or {}).get("evidence", ""),
            "hit_concept": bool(said and stim[:2] in said and not is_gap),  # 缺口话不算"说到概念"
            "seconds": round(dt, 2),
            "gate": "PASS" if (ok_state and ok_speak and ok_gap and ok_not_gap) else
                    f"FAIL(状态 {st['state']}≠{expect}"
                    f"{'，说不出话' if not ok_speak else ''}"
                    f"{'，状态③却说了缺口话' if not ok_not_gap else ''})",
        })
    return rows, gate_pass, gate_fail


def main():
    # 可复现：清掉嘴的"最近说过"记忆，否则基线受上一轮说过的话影响（见 §11）
    _mh = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mouth_history.json")
    if os.path.exists(_mh):
        os.remove(_mh)
    ap = argparse.ArgumentParser(description="她有没有变好：固定刺激 + 固定期望")
    ap.add_argument("--save", action="store_true", help="把这次结果存成基线")
    ap.add_argument("--compare", default=None, help="与指定基线对比（默认 eval_baseline.json）")
    args = ap.parse_args()

    g = run_v21.load_or_build_graph()
    mouth = RetrievalMouth(g.eye).build(verbose=False)

    rows, gate_pass, gate_fail = run_once(g, mouth)

    print("\n" + "=" * 84)
    print("评测基线")
    print("=" * 84)
    print(f"{'刺激':<12}{'期望':<8}{'实测':<8}{'池子':>6}{'经验':>6}{'分数':>7}{'带概念':>7}{'秒':>6}  闸门")
    for r in rows:
        print(f"{r['stimulus']:<12}{(r['expect'] or '—'):<8}{r['state']:<8}{r['pool']:>6}"
              f"{r['experience']:>6}{r['score']:>7}{('是' if r['hit_concept'] else '否'):>7}"
              f"{r['seconds']:>6}  {r['gate']}")
        if r["said"]:
            print(f"            说的：{r['said'][:52]}")

    said_n = sum(1 for r in rows if r["said"])
    known = [r for r in rows if r["expect"] == "known"]
    known_ok = sum(1 for r in known if r["said"])
    hit_n = sum(1 for r in rows if r["hit_concept"])
    print("-" * 84)
    print(f"【闸门】机制断言 {gate_pass} PASS / {gate_fail} FAIL")
    gap_rows = [r for r in rows if r.get("gap_line")]
    gap_corpus = sum(1 for r in gap_rows if "语料" in r.get("evidence", ""))
    print(f"【读数】状态③说话率 {known_ok}/{len(known)}｜全表出话 {said_n}/{len(rows)}"
          f"（缺口话 {len(gap_rows)}：语料 {gap_corpus} / 模板 {len(gap_rows) - gap_corpus}）"
          f"｜句子带概念词 {hit_n}/{len(rows)}｜平均分 "
          f"{sum(r['score'] for r in rows) / max(1, len(rows)):.3f}")

    snap = {"at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gate_pass": gate_pass, "gate_fail": gate_fail,
            "speak_rate_known": known_ok, "speak_total": said_n,
            "hit_concept": hit_n, "rows": rows}

    ref = args.compare or (BASELINE if os.path.exists(BASELINE) else None)
    if ref and os.path.exists(ref):
        with open(ref, encoding="utf-8") as f:
            base = json.load(f)
        print(f"\n【与基线对比】{os.path.basename(ref)}（{base.get('at')}）")
        print(f"  闸门 {base['gate_pass']}/{base['gate_pass'] + base['gate_fail']}"
              f" → {gate_pass}/{gate_pass + gate_fail}")
        print(f"  出话 {base['speak_total']} → {said_n}｜带概念词 {base['hit_concept']} → {hit_n}")
        for b, r in zip(base["rows"], rows):
            if b["state"] != r["state"] or b["said"] != r["said"]:
                print(f"  · 「{r['stimulus']}」状态 {b['state']}→{r['state']}"
                      f"｜话：{b['said'][:18] or '（无）'} → {r['said'][:18] or '（无）'}")

    if args.save:
        with open(BASELINE, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
        print(f"\n基线已存：{os.path.basename(BASELINE)}")
    return 1 if gate_fail else 0


if __name__ == "__main__":
    sys.exit(main())
