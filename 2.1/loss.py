# -*- coding: utf-8 -*-
"""她的 loss 体检（loss.py，2026-10-18）—— 只读，不训练、不改任何东西。

三把尺子，先定义清楚再用：
  ① 检索：留出问法上，正确卡（可以有多张）的排名、MRR、softmax 负对数似然；
  ② 边：把"路过"（hits）和"帮上忙"（successes/misses）分开量——
     只在**有 success 记录**的边上拟合 length ~ log1p(successes)，样本不足就明说；
  ③ 邻居：对称相似度（i→j 与 j→i 平均），看只用文本能否把真邻居排到随机节点前面。

用法：python loss.py [--sample 120]
"""
import argparse
import math
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import run_v21                                       # noqa: E402
import selfanswer                                    # noqa: E402

HELDOUT = [
    ("我怎么知道自己忘了什么？", ("遗忘", "休眠", "lifecycle")),
    ("谁来决定我每轮读多少？", ("intake", "带宽")),
    ("为什么我的句子会消失？", ("句库", "importance")),
    ("新东西怎么挂到旧记忆上？", ("新概念", "弱边")),
    ("我为啥先找自己说过的话？", ("分侧门槛", "说话人")),
    ("缓存什么时候作废？", ("失效", "指纹")),
    ("我的图有哪些字段？", ("数据模型",)),
    ("中继器什么时候退休？", ("中继器", "退休")),
    ("importance 掉到多少会睡？", ("0.1", "休眠")),
    ("为什么均值不能拿来下结论？", ("均值", "重尾")),
]


# ---------------- 通用 ----------------
def fit_line(xs, ys):
    n = len(xs)
    if n < 2:
        return {"n": n, "a": 0.0, "b": 0.0, "r2": 0.0, "e": 0.0}
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx if sxx else 0.0
    a = my - b * mx
    res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    tot = sum((y - my) ** 2 for y in ys) or 1.0
    return {"n": n, "a": a, "b": b, "r2": 1 - res / tot, "e": res / n}


def softmax_probs(scores, T):
    m = max(scores)
    ex = [math.exp((s - m) / T) for s in scores]
    z = sum(ex) or 1.0
    return [x / z for x in ex]


# ---------------- ① 检索 ----------------
def retrieval_metrics(g, cards, questions=None, T=0.2):
    questions = questions or HELDOUT
    rows = []
    for q, want in questions:
        scored, _f = selfanswer.score_cards(g, q, cards)
        if not scored:
            continue
        accept = {i for i, (_s, nid, _n, _th) in enumerate(scored)
                  if any(w in g.node_text(nid) for w in want)}
        if not accept:
            continue
        scores = [x[0] for x in scored]
        probs = softmax_probs(scores, T)
        p = sum(probs[i] for i in accept)
        ranks = sorted(i + 1 for i in accept)
        rows.append({"q": q, "rank": ranks[0], "loss": -math.log(max(p, 1e-12)),
                     "rr": 1.0 / ranks[0], "name": scored[ranks[0] - 1][2]})
    if not rows:
        return None
    n = len(rows)
    return {
        "n": n,
        "top1": sum(1 for r in rows if r["rank"] == 1),
        "top3": sum(1 for r in rows if r["rank"] <= 3),
        "mrr": sum(r["rr"] for r in rows) / n,
        "mean_rank": sum(r["rank"] for r in rows) / n,
        "loss": sum(r["loss"] for r in rows) / n,
        "rows": rows,
    }


# ---------------- ② 边 ----------------
def edge_metrics(g):
    edges = list(g.edges.values())
    n = len(edges)
    hits_x = [math.log1p(float(e.get("hits", 0))) for e in edges]
    lens = [float(e.get("length", 1.0)) for e in edges]
    traffic = fit_line(hits_x, lens)

    succ_edges = [(float(e.get("successes", 0)), float(e.get("length", 1.0)))
                  for e in edges]
    pos = [(s, l) for s, l in succ_edges if s > 0]
    zero = [l for s, l in succ_edges if s <= 0]
    success = None
    if len(pos) >= 10:
        success = fit_line([math.log1p(s) for s, _l in pos], [l for _s, l in pos])
        success["mean_pos"] = sum(l for _s, l in pos) / len(pos)
        success["mean_zero"] = (sum(zero) / len(zero)) if zero else None
        success["n_pos"] = len(pos)
        success["n_zero"] = len(zero)

    # 有反馈（success+miss）的边：成功率与边长
    fb = []
    for e in edges:
        s = float(e.get("successes", 0))
        m = float(e.get("misses", 0))
        if s + m > 0:
            fb.append((s / (s + m), float(e.get("length", 1.0))))
    rate = None
    if fb:
        good = [l for r, l in fb if r >= 0.5]
        bad = [l for r, l in fb if r < 0.5]
        rate = {"n": len(fb),
                "mean_good": (sum(good) / len(good)) if good else None,
                "mean_bad": (sum(bad) / len(bad)) if bad else None}

    return {"n": n, "traffic": traffic,
            "n_succ": len(pos), "n_zero": len(zero),
            "success": success, "rate": rate}


# ---------------- ③ 邻居 ----------------
def neighbor_metrics(g, sample=120, seed=7):
    rng = random.Random(seed)
    nodes = []
    for nid, n in g.nodes.items():
        deg = len(g._adj.get(nid, ()))
        if 2 <= deg <= 15 and len(n.get("name") or "") >= 6:
            nodes.append(nid)
    if len(nodes) < 10:
        return None
    sample = min(sample, len(nodes))
    picked = rng.sample(nodes, sample)
    all_ids = list(g.nodes)
    ranks, aucs, losses = [], [], []
    for nid in picked:
        nbrs = [nb for nb, _eid in g._adj.get(nid, ()) if nb in g.nodes][:4]
        if not nbrs:
            continue
        pool = [x for x in all_ids if x != nid and x not in nbrs]
        negs = rng.sample(pool, min(12, len(pool)))
        cand = nbrs + negs
        ti = g.node_text(nid)
        # 对称相似度：i→j 与 j→i 平均，避免方向偏置
        scores = []
        for c in cand:
            tc = g.node_text(c)
            scores.append(0.5 * (g.eye.measure(ti, tc) + g.eye.measure(tc, ti)))
        probs = softmax_probs(scores, 0.1)
        for i in range(len(nbrs)):
            rank = 1 + sum(1 for s in scores if s > scores[i])
            ranks.append(rank / len(cand))
            neg_scores = scores[len(nbrs):] or [0.0]
            aucs.append(sum(1 for s in neg_scores if s < scores[i]) / len(neg_scores))
            losses.append(-math.log(max(probs[i], 1e-12)))
    if not ranks:
        return None
    n = len(ranks)
    return {"sample": sample, "pairs": n,
            "percentile": sum(ranks) / n,
            "auc": sum(aucs) / n,
            "loss": sum(losses) / n}


# ---------------- 打印 ----------------
def main():
    ap = argparse.ArgumentParser(description="她的 loss 体检（只读）")
    ap.add_argument("--sample", type=int, default=120)
    args = ap.parse_args()
    g = run_v21.load_or_build_graph()
    cards = selfanswer.candidates(g)
    print(f"图 {len(g.nodes)} 节点 / {len(g.edges)} 边｜卡 {len(cards)} 张\n")

    print("=== ① 检索 loss（留出问法，可有多张正确卡）===")
    r = retrieval_metrics(g, cards)
    if not r:
        print("  没有可评的题")
    else:
        for row in r["rows"]:
            print(f"  「{row['q']}」第 {row['rank']} 名｜loss {row['loss']:.3f}｜{row['name'][:32]}")
        print(f"  合计 {r['n']}｜Top1 {r['top1']}｜Top3 {r['top3']}"
              f"｜MRR {r['mrr']:.3f}｜平均排名 {r['mean_rank']:.1f}｜平均 loss {r['loss']:.3f}")
        print(f"  对照：随机平均排名 {(len(cards)+1)/2:.1f}｜随机 Top3 {3/len(cards):.1%}")

    print("\n=== ② 边：路过 vs 帮上忙（分开量）===")
    e = edge_metrics(g)
    t = e["traffic"]
    print(f"  路过(hits)：{e['n']} 条｜length = {t['a']:.3f} + {t['b']:.3f}·log1p(hits)"
          f"｜R² {t['r2']:.4f}｜E {t['e']:.4f}  —— 只作参考，不是成功")
    print(f"  帮上忙(successes>0)：{e['n_succ']} 条（无记录 {e['n_zero']} 条）")
    s = e["success"]
    if s:
        print(f"    length = {s['a']:.3f} + {s['b']:.3f}·log1p(successes)"
              f"｜R² {s['r2']:.4f}｜E {s['e']:.4f}"
              f"｜{'符合' if s['b'] < 0 else '不符合'}“帮上忙的边更短”")
        if s["mean_zero"] is not None:
            print(f"    有 success 的平均边长 {s['mean_pos']:.3f}｜没有的 {s['mean_zero']:.3f}")
    else:
        print("    样本 <10，先不下结论（这正是‘尺子先修好’要防的）")
    if e["rate"]:
        rr = e["rate"]
        print(f"  有成功率的边 {rr['n']} 条｜成功率≥50% 平均边长 "
              f"{rr['mean_good'] if rr['mean_good'] is not None else '—'}"
              f"｜<50% {rr['mean_bad'] if rr['mean_bad'] is not None else '—'}")

    print("\n=== ③ 邻居：只凭文本预测真邻居（对称）===")
    nb = neighbor_metrics(g, args.sample)
    if nb:
        print(f"  抽样 {nb['sample']} 节点｜正例 {nb['pairs']} 对"
              f"｜正例百分位 {nb['percentile']:.2%}（随机 50%）"
              f"｜AUC {nb['auc']:.3f}｜loss {nb['loss']:.3f}")
    else:
        print("  可用节点太少")


if __name__ == "__main__":
    main()
