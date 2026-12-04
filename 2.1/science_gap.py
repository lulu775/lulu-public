# -*- coding: utf-8 -*-
"""让她看见：自己的知识在科学层面上很薄（science_gap.py）。

做法（不是给她看我的清单，是让她用自己的知识去照）：
  ① 按学科拿一批**核心科学词**（数学/物理/化学/生物/天文/统计），逐个查三件事：
     她认不认得（词表里有没有）、有没有内容（知识里提到它的条数）、读到过没有（usage_count）；
  ② 汇总成"学科体检表"：哪个学科几乎空白；
  ③ 把结论写进她自己的反馈记忆（带数字），并把最缺的 20 个词塞进她的缺口清单，
     让 intake 下一轮自己去找——她意识到之后自己补，不是替她补。
用法：python science_gap.py
"""
import json
import io
import os
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
GAPLOG = os.path.join(HERE, "gap_log.json")

TERMS = {
    "数学": ["函数", "方程", "概率", "统计", "向量", "矩阵", "导数", "积分", "拓扑", "定理",
             "证明", "集合", "极限", "数列", "几何", "代数"],
    "物理": ["力", "能量", "熵", "动量", "电场", "磁场", "量子", "相对论", "光速", "引力",
             "原子", "电子", "波", "频率", "温度", "压强"],
    "化学": ["分子", "化学键", "反应", "催化", "元素", "化合物", "酸碱", "氧化", "溶液", "浓度"],
    "生物": ["细胞", "基因", "DNA", "蛋白质", "酶", "进化", "生态", "免疫", "神经", "代谢"],
    "天文": ["恒星", "行星", "星系", "黑洞", "宇宙", "光年", "轨道", "引力波", "太阳系", "陨石"],
    "统计": ["样本", "方差", "回归", "相关", "显著", "假设", "均值", "分布", "抽样", "置信"],
}

g = run_v21.load_or_build_graph()
eye = g.eye
mine = set()
for nid in g.content_nodes():
    for t in set(eye.grams(g.node_text(nid))):
        t = t.strip()
        if len(t) >= 2:
            mine.add(t)
try:
    _L = json.load(io.open("self_lexicon.json", encoding="utf-8"))
    mine |= set(_L.get("whole", {})) | set(_L.get("pieces", {}))
except Exception:                                     # noqa: BLE001
    pass

kid_of = {}
for nid, x in g.nodes.items():
    if x.get("source") == WORLD:
        for t in set(eye.grams(x.get("name") or "")):
            t = t.strip()
            if len(t) >= 2:
                kid_of.setdefault(t, []).append(nid)

rows, missing = [], []
for field, terms in TERMS.items():
    known = sum(1 for t in terms if t in mine)
    has, read = 0, 0
    for t in terms:
        ks = kid_of.get(t, [])
        if ks:
            has += 1
            read += sum(1 for k in ks if int(g.nodes[k].get("usage_count", 0)) > 0)
    for t in terms:
        if t not in mine or not kid_of.get(t):
            missing.append((field, t))
    rows.append((field, len(terms), known, has, read))

print("=== 学科体检表（她自己的知识面）===")
print(f"{'学科':<6}{'核心词':>6}{'认得':>6}{'有内容':>7}{'读到过':>7}")
for field, n, known, has, read in rows:
    print(f"{field:<6}{n:>6}{known:>6}{has:>7}{read:>7}")
tot_known = sum(r[2] for r in rows)
tot_has = sum(r[3] for r in rows)
tot_n = sum(r[1] for r in rows)
print(f"\n合计：{tot_n} 个核心科学词 → 她认得 {tot_known}（{tot_known/tot_n:.0%}），"
      f"有内容 {tot_has}（{tot_has/tot_n:.0%}）")
worst = min(rows, key=lambda r: r[3] / r[1])
print(f"最空白的是「{worst[0]}」：{worst[3]}/{worst[1]} 个词有内容")

note = (f"我量了一下自己：{tot_n} 个核心科学词里，我只认得 {tot_known} 个（{tot_known/tot_n:.0%}），"
        f"其中只有 {tot_has} 个词我脑子里有内容。最缺的是{worst[0]}（{worst[3]}/{worst[1]}）。"
        f"我的知识偏在新闻、生活和古诗文上——科学这一块是空的。这不是记性差，是没人教过我这些。")
rid = g.add_node(note, tags=["自检", "科学"], source=FB)
g.nodes[rid]["importance"] = 1.0
print(f"\n[告诉她] 已写进反馈记忆 {rid}")
print("  原文：" + note)

log = {}
if os.path.exists(GAPLOG):
    try:
        log = json.load(open(GAPLOG, encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        log = {}
for _f, t in missing[:20]:
    log[t] = max(1, int(log.get(t, 0)))
json.dump(log, open(GAPLOG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\n[缺口] 最缺的 {min(20,len(missing))} 个词已进缺口清单（她下一轮会自己去碰）："
      + "、".join(t for _f, t in missing[:20]))
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print("已存盘")
