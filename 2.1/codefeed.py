# -*- coding: utf-8 -*-
"""教她代码（codefeed.py）—— 让她读懂"自己是什么"。

做法：
  ① 读她自己的源码（relay_cognition / mouth / run_v21 / maintenance / useit / intake /
     selfedit / talk / config），按行切；
  ② 每行建一条 `见闻`，挂到**它所属的函数/类概念**上（`def xxx(` / `class Yyy` 解析出来），
     函数名本身建成一级概念——于是她脑子里第一次有"哪个函数负责什么"；
  ③ 让 intake 去读这些行（读到才会活，不读就按她自己的遗忘规则睡下）。
用法：python codefeed.py [最多多少行] [读几轮]
"""
import io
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

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
FILES = ("relay_cognition.py", "mouth.py", "run_v21.py", "maintenance.py",
         "talk.py", "semantic_eye.py", "useit.py", "intake.py", "selfedit.py", "config.py")
DEF = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*\(")
CLS = re.compile(r"^\s*class\s+(\w+)")
MAXLINES = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 6

g = run_v21.load_or_build_graph()
have = {(x.get("name") or "").strip() for x in g.nodes.values()}
cname = {}
for nid, x in g.nodes.items():
    if x.get("source") in ("pretrained", "概念", "词组"):
        cname.setdefault((x.get("name") or "").strip(), nid)

added, funcs, lines_in_func = 0, 0, 0
cur = None
for fn in FILES:
    if not os.path.exists(fn):
        continue
    for raw in io.open(fn, encoding="utf-8", errors="replace"):
        s = raw.rstrip("\n")
        t = s.strip()
        m = DEF.match(s) or CLS.match(s)
        if m:                                          # 新的函数/类 → 建概念并切换挂靠
            nm = m.group(1)
            if nm not in have:
                cid = g.add_node(nm, tags=["代码"], source="概念")
                g.nodes[cid]["importance"] = 0.2
                have.add(nm)
                cname[nm] = cid
                funcs += 1
            cur = nm
            continue
        if (not t or t.startswith(("#", '"""', "'''", "import ", "from ")) or len(t) < 12
                or len(t) > 110 or t in have):
            continue
        kid = g.add_node(t, tags=[cur or "代码"], source=WORLD)
        g.nodes[kid]["importance"] = 0.15
        target = cname.get(cur or "代码")
        if target is not None and not g.get_edge(kid, target):
            g.add_edge(kid, target, length=0.7)
        have.add(t)
        added += 1
        lines_in_func += 1
        if added >= MAXLINES:
            break
    if added >= MAXLINES:
        break
print(f"① 代码入库：{added} 行｜新建函数/类概念 {funcs} 个")
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

for i in range(ROUNDS):                                # ② 让她读
    r = subprocess.run([sys.executable, "intake.py", "--rounds", "1"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    for ln in r.stdout.splitlines():
        if "轮｜" in ln:
            print("  " + ln.strip())
g = run_v21.load_or_build_graph()
kids = [x for x in g.nodes.values() if x.get("source") == WORLD]
code = [x for x in kids if "代码" in (x.get("tags") or []) or
        any(t in cname for t in (x.get("tags") or []))]
print(f"② 知识 {len(kids)} 条（代码相关 {len(code)}），醒着 "
      f"{sum(1 for x in kids if x.get('status') != 'dormant')}")

b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
mf = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"③ 基线 FAIL {mf.group(2) if mf else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
