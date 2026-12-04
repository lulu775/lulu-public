# -*- coding: utf-8 -*-
"""给她补科学语料：wiki 摘要 → 拆句 → 入库 → 让她读 → 重测学科表。"""
import io, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE); sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
TERMS = ["方程", "导数", "拓扑", "定理", "数列", "力", "熵", "动量", "磁场", "量子力学",
         "相对论", "光速", "波", "频率", "压强", "化学键", "化合物", "酸碱", "氧化", "溶液",
         "函数", "概率", "统计", "细胞", "基因", "DNA", "蛋白质", "进化", "恒星", "行星",
         "星系", "黑洞", "宇宙", "引力波"]
UA = {"User-Agent": "dsh/1.0 (learning corpus)"}
os.makedirs("corpus/science", exist_ok=True)

g = run_v21.load_or_build_graph(); eye = g.eye
have = {(x.get("name") or "").strip() for x in g.nodes.values()}
cname = {}
for nid, x in g.nodes.items():
    if x.get("source") in ("pretrained", "概念", "词组"):
        cname.setdefault((x.get("name") or "").strip(), nid)

ok, fail, added, newc = [], [], 0, 0
for t in TERMS:
    txt = ""
    try:
        u = "https://zh.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(t)
        d = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA),
                                              timeout=12).read().decode("utf-8"))
        txt = (d.get("extract") or "").strip()
    except Exception as e:                            # noqa: BLE001
        fail.append((t, type(e).__name__))
    if not txt:
        if t not in (f[0] for f in fail):
            fail.append((t, "空"))
        continue
    ok.append(t)
    io.open(f"corpus/science/{t}.txt", "w", encoding="utf-8").write(txt)
    if t not in cname:                                # 该词本身建成概念（她从此"认得"它）
        cid = g.add_node(t, tags=["科学"], source="概念")
        g.nodes[cid]["importance"] = 0.2
        cname[t] = cid; have.add(t); newc += 1
    cid = cname[t]
    for s in re.split(r"[。！？；\n]+", txt):
        s = " ".join(s.split())
        if not (8 <= len(s) <= 100) or s in have:
            continue
        kid = g.add_node(s, tags=[t], source=WORLD)
        g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
        g.add_edge(kid, cid, length=0.7)
        have.add(s); added += 1

print(f"① 取到 {len(ok)} 个词｜失败 {len(fail)} 个 {fail[:6]}")
print(f"   入库知识 {added} 条｜新概念词 {newc} 个")
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

r = subprocess.run([sys.executable, "intake.py", "--rounds", "6"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if "轮｜" in ln or "结束" in ln:
        print("   " + ln.strip())
print("\n② 重测学科表：")
r = subprocess.run([sys.executable, "science_gap.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if any(k in ln for k in ("学科", "数学", "物理", "化学", "生物", "天文", "统计",
                             "合计", "最空白")):
        print("   " + ln.strip())
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n③ 基线 FAIL {m.group(2) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
