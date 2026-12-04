# -*- coding: utf-8 -*-
"""执行她自己的方案（apply_herplan.py）——她提的，我照做。

她的方案（原文记在她记忆里）：
  「把刚断出来的子句当成『我学过但先不说』的东西，先让它们都待在门槛以下（不参与说话），
    等我真需要那句完整的话时再把原句抬回来；这样我的话库不会被半句碎片占住。」

落地：
  ① 所有带「断句」标签的子句 → importance = 0.05（门槛 0.12 以下，不进句库）；
  ② 原句（带「多句合一」标签）→ importance 抬到 0.2（完整、能说）；
  ③ 复测：句库大小、吉他与钢琴是否重新开口、基线。
"""
import os
import re
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402
import mouth as M                                    # noqa: E402

FLOOR = 0.05
PARENT_IMP = 0.2
g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_herplan_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

kids = [nid for nid, x in g.nodes.items() if "断句" in (x.get("tags") or [])]
pars = [nid for nid, x in g.nodes.items() if "多句合一" in (x.get("tags") or [])]
for nid in kids:
    g.nodes[nid]["importance"] = FLOOR
for nid in pars:
    g.nodes[nid]["importance"] = max(PARENT_IMP, float(g.nodes[nid].get("importance", 0)))
print(f"① 子句 {len(kids)} 条压到 {FLOOR}（不参与说话，但记忆还在）")
print(f"② 原句 {len(pars)} 条抬到 ≥{PARENT_IMP}（完整、能说）")
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
print(f"③ 句库 {len(m.lines)} 句")

print("\n④ 复问：")
for s in ("吉他", "钢琴", "露露", "深海"):
    pool = g.respond_pool(s)
    items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in pool]
    got = talk._MOUTH.speak(items) if talk._MOUTH else None
    print(f"   「{s}」池子 {len(pool):>4}｜{'✅' if got else '❌'} "
          f"{(got or {}).get('said', '（还是没说话）')[:40]}")
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
mm = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
rd = re.search(r"【读数】(.+)", b.stdout)
print(f"\n基线 {mm.group(0) if mm else '?'}")
print(rd.group(1).strip() if rd else "")
