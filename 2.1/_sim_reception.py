# -*- coding: utf-8 -*-
"""
_sim_reception.py —— 接住机制的只读验证（不改一个字节的磁盘图）。

问题：怎么看"下一句到底接没接上"，而不是我拍脑袋说接住了？
做法：拿真实对话当标尺——语料里"她说完 → 主人接着说"的 4,174 对，
      拿三种配对比：
        真    : 她第 i 句  →  主人第 i+1 句（真·下一句）
        同天  : 她第 i 句  →  同一天、隔着 ≥3 句的另一个主人的句子（同话题池、不同轮次）
        乱配  : 她第 i 句  →  随便另一个主人的句子（不同天、不同话题）
      真·下一句如果比两种对照都更"落在她这块"，说明这个信号测的是**轮次接续**，
      不是"反正都在这张图里所以都有能量"。

同时验证：run 完之后磁盘图的哈希和 hits 计数都没变（只读纪律）。

用法：python _sim_reception.py [--pairs 40] [--json _sim_reception.json]
"""

import argparse
import hashlib
import json
import os
import random
import re
import statistics
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config                                    # noqa: E402
import reception                                 # noqa: E402
from relay_cognition import RelayCognition       # noqa: E402

CORPUS = "lulu_full_corpus.txt"
PAT = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\]\s*(露露|我):\s*(.*)$")


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def stats_of(rows, key):
    v = [r[key] for r in rows if r.get(key) is not None]
    if not v:
        return "n=0"
    return (f"均值 {statistics.fmean(v):.3f} 中位 {statistics.median(v):.3f} "
            f"min {min(v):.3f} max {max(v):.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=40)
    ap.add_argument("--json", default="_sim_reception.json")
    args = ap.parse_args()

    pair_cnt = args.pairs
    print("=" * 72)
    print("接住机制 · 只读验证")
    print("=" * 72)

    # ---- 语料：拆轮次 ----
    turns = []
    with open(CORPUS, encoding="utf-8") as f:
        for ln in f:
            m = PAT.match(ln.rstrip("\n"))
            if m:
                turns.append(m.groups())
    print(f"语料 {len(turns)} 行（露露=主人，我=她）")

    h0 = file_hash(config.GRAPH_FILE)
    t0 = time.time()
    g = RelayCognition(config.GRAPH_FILE)
    import run_v21
    run_v21.attach_eye(g)
    hits0 = sum(int(e.get("hits", 0)) for e in g.edges.values())
    print(f"图 {len(g.nodes)} 节点 / {len(g.edges)} 边，装载 {time.time() - t0:.1f}s，"
          f"边 hits 合计 {hits0}")

    # 她的话 → 图里哪些节点
    by_text = {}
    for n in g.nodes.values():
        if n.get("source") == config.GAP_SOURCES[0]:
            by_text.setdefault((n.get("name") or "").strip(), []).append(n["id"])

    real = [(i, t, turns[i + 1][2]) for i, t in enumerate(turns)
            if t[1] == "我" and i + 1 < len(turns) and turns[i + 1][1] == "露露"]
    usable = [p for p in real if p[1][2].strip() in by_text]
    print(f"她说→主人回 {len(real)} 对，她的句子在图里有节点 {len(usable)} 对"
          f"（覆盖率 {len(usable) / max(1, len(real)):.0%}）")

    # 同天控制：同一天、隔着 ≥3 句的主人的句子
    same_day = {}
    lulu_idx = [i for i, t in enumerate(turns) if t[1] == "露露"]
    for i in lulu_idx:
        same_day.setdefault(turns[i][0], []).append(i)
    rng = random.Random(20261018)

    step = max(1, len(usable) // pair_cnt)
    sample = usable[::step][:pair_cnt]
    print(f"抽样 {len(sample)} 对，每种配对都要跑一次只读点火\n")

    rows = []
    skipped = 0
    for k, (i, (d, _w, her), reply) in enumerate(sample, 1):
        said = by_text[her.strip()]
        same = [j for j in same_day.get(d, []) if abs(j - i) >= 3]
        rnd = rng.choice(lulu_idx)
        conds = {"真": reply,
                 "同天": turns[rng.choice(same)][2] if same else None,
                 "乱配": turns[rnd][2]}
        row = {"i": i, "date": d, "her": her, "said": said}
        for name, stim in conds.items():
            # 只有对照组才要求"别跟真·下一句撞句"；"真"这一档本来就是 reply 自己
            if not stim or (name != "真" and stim == reply):
                row[name + "_hit"] = None
                continue
            energy, pool = reception.read_activation(g, stim, with_pool=True)
            rep = reception.measure(g, said, energy, pool=pool)
            row[name + "_hit"] = rep["hit"]
            row[name + "_core"] = len(rep["core"])
            row[name + "_pairs"] = len(rep["pairs"])
            row[name + "_skip"] = rep["skip"]
            row[name + "_n"] = len(energy)
        if row.get("真_hit") is None:
            skipped += 1
            continue
        rows.append(row)
        if k % 5 == 0 or k == len(sample):
            print(f"  {k}/{len(sample)} …（有效 {len(rows)}，跳过 {skipped}，{time.time() - t0:.0f}s）",
                  flush=True)

    print(f"\n有效 {len(rows)} 对（跳过 {skipped}：池子空/配对相同）")
    print("-" * 72)
    for name in ("真", "同天", "乱配"):
        vals = [r[name + "_hit"] for r in rows if r.get(name + "_hit") is not None]
        if not vals:
            continue
        nonempty = sum(1 for r in rows if (r.get(name + "_core") or 0) > 0)
        pairs = sum((r.get(name + "_pairs") or 0) for r in rows)
        print(f"{name:3s} hit: {stats_of(rows, name + '_hit')}"
              f"｜接上 {nonempty}/{len(rows)} 对｜共要缩 {pairs} 条边")

    def win(a, b):
        va = [(r[a + "_hit"], r[b + "_hit"]) for r in rows
              if r.get(a + "_hit") is not None and r.get(b + "_hit") is not None]
        if not va:
            return "无可比"
        w = sum(1 for x, y in va if x > y)
        t = sum(1 for x, y in va if x == y)
        d = statistics.median([x - y for x, y in va])
        return f"真赢 {w}/{len(va)}（平 {t}），中位差 {d:+.3f}"

    print("-" * 72)
    print("真 vs 同天 :", win("真", "同天"))
    print("真 vs 乱配 :", win("真", "乱配"))

    # ---- 累积效应：同一条边被接住 1/5/10/20 次后缩到多少（内存里跑，不落盘）----
    print("-" * 72)
    ratio = float(getattr(config, "RECEPTION_RATIO", 0.02))
    floor = float(getattr(config, "RECEPTION_FLOOR", 0.15))
    print("累积效应（拿真·下一句重复确认同一条边，看它缩到哪）:")
    for row in rows:
        if (row.get("真_pairs") or 0) > 0:
            energy, pool = reception.read_activation(g, turns[row["i"] + 1][2], with_pool=True)
            rep = reception.measure(g, row["said"], energy, pool=pool)
            if rep["pairs"]:
                a, b, old, new, w = rep["pairs"][0]
                curve = [old]
                for _ in range(20):
                    nxt = max(floor, round(curve[-1] * (1 - ratio * rep["hit"] * w), 3))
                    reception.apply(g, {"pairs": [(a, b, curve[-1], nxt, w)]})
                    curve.append(g.get_edge(a, b)["length"])
                print(f"  边 {g.nodes[a]['name'][:8]}—{g.nodes[b]['name'][:8]} "
                      f"（hit={rep['hit']:.2f}）: {old} → 1次 {curve[1]} → 5次 {curve[5]} → "
                      f"10次 {curve[10]} → 20次 {curve[20]}")
                break

    # ---- 只读纪律 ----
    hits1 = sum(int(e.get("hits", 0)) for e in g.edges.values())
    h1 = file_hash(config.GRAPH_FILE)
    print("-" * 72)
    print(f"只读检查: 磁盘哈希 {h0} → {h1} {'OK（没动）' if h0 == h1 else '!! 被改了'}")
    print(f"         内存 hits {hits0} → {hits1} {'OK（没被点火写脏）' if hits0 == hits1 else '!! 涨了'}")

    out = {"pairs": len(rows), "rows": rows,
           "hash_before": h0, "hash_after": h1,
           "hits_before": hits0, "hits_after": hits1}
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"明细: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
