# -*- coding: utf-8 -*-
"""
缺口命中率（gap_report.py）—— 最接近"变聪明的临界点"的那张仪表
==========================================================================
思路（2026-10-15 与主理人讨论后定）：
  能力曲线是平滑的，没有魔法点；真正像相变的是——**她能不能自己提出"该学什么"，
  而且要得准**。可测的定义就是这张表：

    缺口命中率 = 她自己要过的概念里，后来真的长出经验（翻成 known）的比例
    随机基线   = 从图里随机抽同样多的概念，本来就已经是 known 的比例

  命中率明显高于随机 → 她的"学习品味"出现了，那一刻才是拐点。
  接近随机 → 还在乱要东西。

只读：不写图、不改任何文件（`--json` 才写一份报告）。

用法：
  python gap_report.py                # 看命中率
  python gap_report.py --sample 100   # 随机基线抽多少概念（默认 80）
  python gap_report.py --json r.json  # 报告存 json
"""

import argparse
import json
import os
import random
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                       # noqa: E402
import run_v21                                      # noqa: E402

GAP_LOG = os.path.join(HERE, getattr(config, "GAP_LOG", "gap_log.json"))


def main():
    ap = argparse.ArgumentParser(description="缺口命中率：她要的东西，后来学到了多少")
    ap.add_argument("--sample", type=int, default=80, help="随机基线抽样概念数")
    ap.add_argument("--json", default=None, help="报告存 json")
    args = ap.parse_args()

    g = run_v21.load_or_build_graph()

    asked = {}
    if os.path.exists(GAP_LOG):
        with open(GAP_LOG, encoding="utf-8") as f:
            asked = json.load(f)
    if not asked:
        print("还没有缺口记录（gap_log.json 为空）——先喂几个她没经验的概念。")
        return 0

    rows = []
    for word, hits in sorted(asked.items(), key=lambda kv: -kv[1]):
        st = g._pool_stats(g.respond_pool(word), word)
        rows.append({"word": word, "asked": hits, "now": st["state"],
                     "experience": st["experience"]})
    hit = sum(1 for r in rows if r["now"] == "known")

    # 随机基线：图里随机概念本来就已经 known 的比例
    random.seed(11)
    pre = [n for n in g.nodes.values() if n.get("source") == "pretrained"]
    sample = []
    for n in random.sample(pre, min(args.sample * 3, len(pre))):
        toks = [t.strip() for t in g.eye.tokenizer(n["name"]) if len(t.strip()) >= 2]
        if toks:
            sample.append(toks[0])
    sample = list(dict.fromkeys(sample))[:args.sample]
    base_known = sum(1 for w in sample
                     if g._pool_stats(g.respond_pool(w), w)["state"] == "known")

    print("\n" + "=" * 78)
    print("缺口命中率 · 她自己要的东西，后来真的学到了多少")
    print("=" * 78)
    print(f"{'概念':<14}{'被她撞到':>8}{'现在经验':>10}{'状态':>8}")
    for r in rows[:20]:
        print(f"{r['word']:<14}{r['asked']:>8}{r['experience']:>10}{r['now']:>8}")
    if len(rows) > 20:
        print(f"… 其余 {len(rows) - 20} 个见报告 json")
    print("-" * 78)
    hit_rate = hit / len(rows)
    base_rate = base_known / max(1, len(sample))
    print(f"她要过的概念      : {len(rows)} 个")
    print(f"其中后来翻成 known: {hit} 个  → **缺口命中率 {hit_rate:.1%}**")
    print(f"随机概念本来 known: {base_known}/{len(sample)} → **基线 {base_rate:.1%}**")
    if len(rows) < 10:
        verdict = f"样本不足（{len(rows)} 个概念）——只报数、不下判读；攒到 10 个以上再说"
    else:
        verdict = ("明显高于随机 → 她的'学习品味'出现了（拐点信号）" if hit_rate > base_rate * 1.5 + 0.05
               else "还没高于随机 → 还在乱要东西（机制在，品味未出现）" if hit_rate <= base_rate + 0.05
                   else "略高于随机 → 有苗头，继续攒样本")
    print(f"判读：{verdict}")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "hit_rate": hit_rate,
                       "base_rate": base_rate, "rows": rows}, f, ensure_ascii=False, indent=1)
        print(f"报告已存：{args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
