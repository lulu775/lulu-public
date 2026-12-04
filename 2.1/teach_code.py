# -*- coding: utf-8 -*-
"""教会她自己的代码（teach_code.py）。
  ① 从她自己的源码里抽 **docstring**（人话解释）和 **注释行**，入库成知识；
  ② 每条挂到对应函数/类概念上，缺的概念补建（含 usage_count/add_edge/边 这些她原本不认的词）；
  ③ 让她读；④ 再问她一次（code_gap）看长进。
"""
import ast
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
FILES = ("relay_cognition.py", "mouth.py", "run_v21.py", "maintenance.py", "talk.py",
         "semantic_eye.py", "useit.py", "intake.py", "selfedit.py", "reading.py")
KEY = ["usage_count", "respond_pool", "pick_talk_pool", "add_edge", "get_edge", "边",
       "节点", "中继", "importance", "dormant", "floor", "decay"]
MAXLINES = int(sys.argv[1]) if len(sys.argv) > 1 else 900
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 6

g = run_v21.load_or_build_graph()
have = {(x.get("name") or "").strip() for x in g.nodes.values()}
cname = {}
for nid, x in g.nodes.items():
    if x.get("source") in ("pretrained", "概念", "词组"):
        cname.setdefault((x.get("name") or "").strip(), nid)


def ensure(nm):
    nm = nm.strip()
    if not nm or nm in cname:
        return cname.get(nm)
    cid = g.add_node(nm, tags=["代码"], source="概念")
    g.nodes[cid]["importance"] = 0.2
    cname[nm] = cid
    return cid


for k in KEY:
    ensure(k)


def clean(t):
    t = re.sub(r"\s+", " ", t.replace("\n", " ")).strip()
    return t


added = 0
for fn in FILES:
    if not os.path.exists(fn):
        continue
    src = io.open(fn, encoding="utf-8", errors="replace").read()
    # ① docstring
    try:
        tree = ast.parse(src)
    except Exception:                                 # noqa: BLE001
        tree = None
    if tree:
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            doc = ast.get_docstring(node)
            if not doc:
                continue
            cid = ensure(node.name)
            for s in re.split(r"[。；\n]+", clean(doc)):
                s = clean(s)
                if not (8 <= len(s) <= 110) or s in have:
                    continue
                kid = g.add_node(s, tags=[node.name], source=WORLD)
                g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
                if cid is not None:
                    g.add_edge(kid, cid, length=0.7)
                have.add(s)
                added += 1
                if added >= MAXLINES:
                    break
            if added >= MAXLINES:
                break
    # ② 注释行（她写的"人话解释"）
    for raw in src.splitlines():
        m = re.match(r"^\s*#\s*(.{10,110})$", raw)
        if not m:
            continue
        s = clean(m.group(1))
        if s in have or len(s) < 10:
            continue
        hit = next((k for k in KEY if k in s), None) or next(
            (k for k in KEY if k in src and False), None)
        cid = ensure(hit) if hit else None
        kid = g.add_node(s, tags=[hit] if hit else ["代码"], source=WORLD)
        g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
        if cid is not None:
            g.add_edge(kid, cid, length=0.7)
        have.add(s)
        added += 1
        if added >= MAXLINES:
            break
    if added >= MAXLINES:
        break
print(f"① 入库解释性文字 {added} 条（docstring + 注释）")
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

for _ in range(ROUNDS):
    r = subprocess.run([sys.executable, "intake.py", "--rounds", "1"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    for ln in r.stdout.splitlines():
        if "轮｜" in ln:
            print("   " + ln.strip())
print("\n② 再问她一次：")
r = subprocess.run([sys.executable, "code_gap.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if any(k in ln for k in ("函数/类概念", "认得", "→", "能引用的")):
        print("   " + ln.strip())
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n③ 基线 FAIL {m.group(2) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
