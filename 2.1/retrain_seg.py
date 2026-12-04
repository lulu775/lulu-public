# -*- coding: utf-8 -*-
"""让她重新训练自己的断句（retrain_seg.py）。

她现在的问题不是"不认识词"，是**一句里塞了好几句**（入库时按标点拆，可原文有时没标点）。
做法全用她自己的数据，不借外部规则：
  ① 从她自己那些**短记忆**（≤40 字）学两件事：
     · 正常句子长度（中位数、p90）
     · **句子开头的词**（"我/你/那/然后/嗯/所以/可是…" 这些在她记忆里高频出现的起头）
  ② 对超长记忆（>2 倍中位数 或 含 ≥2 个句末标点）找**切点**：
     切点后两个字是她的高频句首 → 就在那里断；
  ③ 断开后：新建两条子节点（同一来源），原节点标「多句合一」并把在意程度打下去；
     **不删**——她记忆里本来是连着的，现在她学会把它分成两句。
"""
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

world = getattr(config, "SOURCE_WORLD", "见闻")
g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_seg_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

# ① 从她的短记忆里学长度与句首
short = [re.sub(r"\s+", "", x.get("name") or "") for x in g.nodes.values()
         if 6 <= len(re.sub(r"\s+", "", x.get("name") or "")) <= 40]
lens = sorted(len(s) for s in short)
med = lens[len(lens) // 2] if lens else 18
p90 = lens[int(len(lens) * 0.9)] if lens else 40
starts = Counter(s[:2] for s in short if len(s) >= 4)
bad_start = {k for k, v in starts.items() if v < 8}
print(f"① 从 {len(short)} 条短记忆学到：正常句长中位 {med}、p90 {p90}；"
      f"句首词 {len(starts)} 个（例：{[k for k, _v in starts.most_common(6)]}）")

# ② 找超长/多句的记忆
def too_long(t):
    return len(t) > max(2 * med, 60) or len(re.findall(r"[。！？]", t)) >= 2


cand = [(nid, re.sub(r"\s+", "", x.get("name") or ""), x.get("source"))
        for nid, x in g.nodes.items()
        if x.get("source") in ("对话", "检索", world, "自动生长") and too_long(
            re.sub(r"\s+", "", x.get("name") or ""))]
print(f"② 超长/多句合一的记忆 {len(cand)} 条，例：")
for _n, t, _s in cand[:5]:
    print(f"    ({len(t)}字) {t[:56]}")

split_ok = 0
for nid, t, src in cand:
    cut = None
    for i in range(med // 2, min(len(t) - med // 2, 2 * med)):
        seg = t[i:i + 2]
        if seg in starts and seg not in bad_start:
            cut = i
            break
    if cut is None:
        cut = len(t) // 2
    a, b = t[:cut], t[cut:]
    if len(a) < 6 or len(b) < 6:
        continue
    have = set()
    for m in g.nodes.values():
        have.add(re.sub(r"\s+", "", m.get("name") or ""))
    for piece in (a, b):
        if piece in have:
            continue
        kid = g.add_node(piece, tags=["断句"], source=src or world)
        g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
        if not g.get_edge(kid, nid):
            g.add_edge(kid, nid, length=0.5)          # 连着原句，但可以单独说
        have.add(piece)
    x = g.nodes.get(nid)
    x["importance"] = round(max(0.02, float(x.get("importance", 0.3)) * 0.4), 4)
    x["tags"] = list(dict.fromkeys((x.get("tags") or []) + ["多句合一"]))
    split_ok += 1
print(f"③ 断开 {split_ok} 条（生成子句、原句降权，一条没删）")

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

out = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "吉他 露露 钢琴 深海",
                      "--no-search"], capture_output=True, text=True, encoding="utf-8",
                     errors="replace")
print("\n④ 复问：")
for ln in out.stdout.splitlines():
    if "她开口了" in ln:
        print("   " + ln.split("「")[-1].split("」")[0][:56])
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n基线 {m.group(0) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
