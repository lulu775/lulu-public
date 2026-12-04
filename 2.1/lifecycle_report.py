# -*- coding: utf-8 -*-
"""她到底在忘什么（lifecycle_report.py）—— 一个按**真实字段**读数的工具。

为什么要有它：我前面二十轮用的计数是 `n.get("dormant")`，而引擎里的休眠标记是
`n["status"] == "dormant"`（relay_cognition.py:393/555/650）。字段名猜错，
所有"休眠 0 / 淘汰没发生"的结论全部作废。这个工具只用引擎自己认的字段：
  · status（active / dormant）
  · importance（被激活时会 +importance_growth，所以它确实是"对抗衰落的能力"）

用法：
  python lifecycle_report.py              # 只读：现状体检
  python lifecycle_report.py --sink       # 把"只为认字"的软节点压到地板之下（默认 0.05）
  python lifecycle_report.py --maintain   # 跑一轮维护，前后各报一次，看谁真的睡了
"""
import os
import subprocess
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

SOFT = (getattr(config, "SOURCE_RESOURCE", "资料"), getattr(config, "SOURCE_WORLD", "见闻"),
        getattr(config, "SOURCE_LEXICON", "词表"))
FLOOR = 0.05
DORMANT_FLOOR = getattr(config, "MAINTAIN_DORMANT_FLOOR", 0.1)


def report(g, tag):
    st = Counter()
    soft = Counter()
    below = 0
    for nid, x in g.nodes.items():
        s = x.get("source", "?")
        status = x.get("status", "active")
        st[(s, status)] += 1
        if s in SOFT:
            imp = float(x.get("importance", 0))
            soft["低于休眠门槛" if imp < DORMANT_FLOOR else "在门槛之上"] += 1
            below += (imp < DORMANT_FLOOR)
    tot_dormant = sum(v for (s, status), v in st.items() if status == "dormant")
    print(f"\n[{tag}] 节点 {len(g.nodes)}｜休眠 {tot_dormant}（门槛 importance < {DORMANT_FLOOR}）")
    for s in sorted({k[0] for k in st}):
        a, d = st.get((s, "active"), 0), st.get((s, "dormant"), 0)
        print(f"    {s:<8} active {a:>6}｜dormant {d:>5}")
    print(f"    软节点（资料/见闻/词表）{sum(soft.values())}：在门槛之上 {soft['在门槛之上']}，"
          f"低于门槛 {below}")
    return tot_dormant, below


g = run_v21.load_or_build_graph()
report(g, "现状")

if "--sink" in sys.argv:
    n = 0
    for nid, x in g.nodes.items():
        if x.get("source") not in SOFT:
            continue
        if float(x.get("importance", 0)) < FLOOR:
            continue
        x["importance"] = FLOOR
        n += 1
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    print(f"\n[sink] 把 {n} 个软节点压到 {FLOOR}（低于休眠门槛 {DORMANT_FLOOR}）")
    g = run_v21.load_or_build_graph()
    report(g, "压完之后")

if "--maintain" in sys.argv:
    before = report(g, "维护前")
    r = subprocess.run([sys.executable, "run_v21.py", "--maintain"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    for ln in r.stdout.splitlines():
        if any(k in ln for k in ("【规模】", "【遗忘】", "转休眠", "衰减")):
            print("   ", ln.strip())
    g = run_v21.load_or_build_graph()
    after = report(g, "维护后")
    print(f"\n休眠变化：{before[0]} → {after[0]}（+{after[0]-before[0]}）"
          f"｜低于门槛的软节点：{before[1]} → {after[1]}")
