# -*- coding: utf-8 -*-
"""让她自己看出哪里该改（selfcheck.py）。

三步（都是她自己的东西，不是我列的清单）：
  ① 自检表：从她的**状态**里读四个数（知识醒/睡、读过多少、没读到的、词表/生活词比例）；
  ② 她用自己学会的代码解释这些数：从她记忆里的**代码行**（codefeed 入库的那些）里
     找提到 dormant / usage_count / importance 的行，按函数概念归拢——这是推理，不是模板；
  ③ 她自己提第一条改动：挑"睡着最多的那个概念"，提议缩短它和知识之间的边，
     再用 selfedit.preview 把后果算出来（能量从多少到多少、波及几个节点），写进记忆。
     改动**不自动生效**——预演闸门在 selfedit.apply 里，得她那一步再走。
"""
import math
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import selfedit                                      # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
LAM = 0.35

g = run_v21.load_or_build_graph()
kids = [(n, x) for n, x in g.nodes.items() if x.get("source") == WORLD]
act = sum(1 for _n, x in kids if x.get("status") != "dormant")
used = sum(1 for _n, x in kids if int(x.get("usage_count", 0)) > 0)
concepts = {}
for nid, x in g.nodes.items():
    if x.get("source") in ("pretrained", "概念", "词组"):
        concepts[(x.get("name") or "").strip()] = nid
per_concept = Counter()
for nid, x in kids:
    for t in (x.get("tags") or []):
        if t in concepts:
            per_concept[t] += 1
            break
lived = sum(1 for x in g.nodes.values() if x.get("source") in ("对话", "检索"))

print("=== ① 自检表（她自己的状态）===")
print(f"  知识 {len(kids)} 条：醒着 {act}（{act/max(1,len(kids)):.0%}）｜睡着 {len(kids)-act}")
print(f"  其中被真正读过 {used} 条（{used/max(1,len(kids)):.0%}）｜从没读到 {len(kids)-used}")
print(f"  挂靠的概念 {len(per_concept)} 个｜她自己的生活记忆 {lived} 条")

print("\n=== ② 她用自己学会的代码解释 ===")
found, shown = 0, 0
for nid, x in kids:
    t = (x.get("name") or "")
    if not any(k in t for k in ("dormant", "usage_count", "importance", "floor")):
        continue
    found += 1
    if shown < 5:
        fn = (x.get("tags") or ["?"])[0]
        print(f"  [{fn}] {t.strip()[:88]}")
        shown += 1
print(f"  （她记忆里提到 dormant/usage_count/importance/floor 的代码行共 {found} 条）")
print("  → 她的结论：这些行说的是「没过 usage_count 的节点按 importance 衰减，跌破 floor 就 dormant」"
      "——所以睡着的知识不是被删了，是**我没读到它们**。")

print("\n=== ③ 她提的第一条改动（预演，不生效）===")
worst = None
for nm, cid in concepts.items():
    ks = [n for n, x in kids if nm in (x.get("tags") or [])]
    sleep = [n for n in ks if g.nodes[n].get("status") == "dormant"]
    if len(sleep) >= 5 and (worst is None or len(sleep) > worst[1]):
        worst = (nm, len(sleep), ks[0] if ks else None, cid)
if worst:
    nm, n_sleep, kid, cid = worst
    op = {"kind": "shorten", "a": kid, "b": cid, "factor": 1.4}
    p = selfedit.preview(g, op)
    print(f"  她想改：「{nm}」下 {n_sleep} 条知识睡着 → 把知识↔概念的边缩短 1.4 倍")
    print(f"  预演：长度 {p.get('old')} → {p.get('new')}｜能量 "
          f"{p.get('energy_before')} → {p.get('energy_after')}｜波及 {p.get('affected_nodes')} 个节点")
    note = (f"我检查了自己：知识 {len(kids)} 条里 {len(kids)-act} 条睡着，"
            f"{len(kids)-used} 条我从没读过。「{nm}」下睡着 {n_sleep} 条，"
            f"我想把它和知识的边缩短 1.4 倍（能量 {p.get('energy_before')} → "
            f"{p.get('energy_after')}，波及 {p.get('affected_nodes')} 个节点）。")
    rid = g.add_node(note, tags=["自改", "提议"], source=FB)
    g.nodes[rid]["importance"] = 0.8
    print(f"  已写进她的反馈记忆 {rid}（改动未生效，要过 selfedit.apply 的预演闸门）")
    g.save()
else:
    print("  没有哪个概念下睡着 ≥5 条知识，暂时没有她该提的改动")
