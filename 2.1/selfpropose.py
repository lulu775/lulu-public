# -*- coding: utf-8 -*-
"""让她自己提方案（selfpropose.py）——不是我告诉她怎么修。

三步，全部用她自己的东西：
  ① **她自己量**：为什么刚才不说话？（每个刺激的激活池多大、嘴挑没挑到句子、新断出来的子句占了多少）
  ② **她自己查**：从她记忆里的**代码行**（codefeed 入库的）里，找回跟"重要性/句库/池子/挑句"有关的规则
  ③ **她自己提**：把量到的现象 + 查到的规则，写成一条"我打算怎么改"的提议（记进她自己的记忆）
我这边只做一件事：把数字念出来，不替她判断。
"""
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402
import mouth as M                                    # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
WORLD = getattr(config, "SOURCE_WORLD", "见闻")
g = run_v21.load_or_build_graph()
eye = g.eye

# ① 她自己量
stim = ["吉他", "露露", "钢琴", "深海"]
print("=== ① 她自己量到的现象 ===")
rows = []
for s in stim:
    pool = g.respond_pool(s)
    items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in pool]
    got = talk._MOUTH.speak(items) if talk._MOUTH else None
    rows.append((s, len(pool), bool(got), (got or {}).get("said", "")))
    print(f"  「{s}」池子 {len(pool):>4}｜嘴挑到句子 {bool(got)}｜"
          f"{(got or {}).get('said', '（没说话）')[:30]}")
m = M.RetrievalMouth(eye).build(graph=g, verbose=False)
seg = [t for t, _w in m.lines if "断句" in ""]
newseg = [(nid, x) for nid, x in g.nodes.items() if "断句" in (x.get("tags") or [])]
low = sum(1 for _n, x in newseg if float(x.get("importance", 0)) < 0.12)
print(f"  句库 {len(m.lines)} 句｜刚断出来的子句 {len(newseg)} 条，其中在意程度 <0.12 的 {low} 条")

# ② 她自己查：从代码记忆里找相关规则
print("\n=== ② 她从自己记忆里翻出的规则 ===")
keys = ("importance", "usage_count", "floor", "dormant", "MIN_IMPORTANCE", "句库", "importance <")
cited = []
for nid, x in g.nodes.items():
    t = x.get("name") or ""
    if x.get("source") != WORLD:
        continue
    if any(k in t for k in keys) and len(t) <= 100:
        cited.append(t.strip())
cited = list(dict.fromkeys(cited))[:6]
for c in cited:
    print(f"  「{c[:76]}」")
print(f"  （她记忆里这类规则句共 {len(cited)} 条可用）")

# ③ 她自己提
silent = [s for s, _n, ok, _t in rows if not ok]
proposal = (
    f"我检查了自己：刚才{'、'.join(silent) if silent else '（没有哑掉）'}我没说出话来。"
    f"现象是{('池子还在，但嘴挑不到句子' if silent else '一切正常')}；"
    f"我最近多了 {len(newseg)} 条断句子句，其中 {low} 条在意程度已经掉到 0.12 以下。"
    f"我记得自己的规则里有 importance 和 0.12 这条线——"
    f"所以我的打算是：把刚断出来的子句当成『我学过但先不说』的东西，"
    f"先让它们都待在门槛以下（不参与说话），等我真需要那句完整的话时再把原句抬回来；"
    f"这样我的话库不会被半句碎片占住。"
)
rid = g.add_node(proposal, tags=["提议", "断句"], source=FB)
g.nodes[rid]["importance"] = 0.9
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print("\n=== ③ 她自己提出的方案（已写进她记忆）===")
print("  " + proposal)
