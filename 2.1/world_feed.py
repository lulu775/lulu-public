# -*- coding: utf-8 -*-
"""喂世界的正式工具（不是临时脚本）：限流进见闻 → 先看尺子、再看基线，判据写死在文件里。

判据（改之前先看这里）：
  1) 收益尺子：world_reach 的"平均相关见闻" ≥ WORLD_REACH_MIN(0.5) 才算够得着；
  2) 不许伤：基线 3 次跑，FAIL 必须全 0，且「带概念词」中位数不小于喂之前的 -1；
  3) 两个都过 → 保留；任一不过 → 自动回滚。
用法：python world_feed.py [条数] [每概念上限]
"""
import io
import json
import os
import re
import shutil
import subprocess
import statistics as st
import sys
import time
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 800
PER = int(sys.argv[2]) if len(sys.argv) > 2 else 20
world = getattr(config, "SOURCE_WORLD", "见闻")


def baseline():
    r = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    g = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", r.stdout)
    c = re.search(r"句子带概念词 (\d+)/", r.stdout)
    gp = re.search(r"缺口话 (\d+)：语料 (\d+) / 模板 (\d+)", r.stdout)
    return {"fail": int(g.group(2)) if g else -1, "hit": int(c.group(1)) if c else -1,
            "template": int(gp.group(3)) if gp else -1}


def reach():
    r = subprocess.run([sys.executable, "world_reach.py", "40"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    m = re.search(r"相关见闻 ([\d.]+)", r.stdout)
    return float(m.group(1)) if m else -1.0


print("=== 喂之前 ===")
A = [baseline() for _ in range(3)]
print(f"  基线 3 次：FAIL {[a['fail'] for a in A]}｜带概念词 {[a['hit'] for a in A]}"
      f"｜模板兜底 {[a['template'] for a in A]}")

g = run_v21.load_or_build_graph()
bk = os.path.join("corpus", f"backup_feed_before_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bk)
tok2node = {}
for nid, n in g.nodes.items():
    # 锚点必须是她**自己的概念**（预训练概念 + 新建的一级概念）。
    # 上一版用"全库名字"建索引，结果知识全挂到了新闻节点（资料）上——
    # 那些节点不在 GAP_SOURCES 里，永远激活不到，量出来的 0 是假问题。
    if n.get("source") not in ("pretrained", "概念"):
        continue
    for t in g.eye.tokenizer((n.get("name") or "").strip()):
        t = t.strip()
        if 2 <= len(t) <= 6:
            tok2node.setdefault(t, nid)
have = {(n.get("text") or n.get("name") or "") for n in g.nodes.values()}
per, added = Counter(), 0
for line in io.open("corpus/serious_clean.txt", encoding="utf-8", errors="replace"):
    s = " ".join(line.split())
    if not (6 <= len(s) <= 40) or s in have:
        continue
    toks = [t for t in g.eye.tokenizer(s) if t in tok2node]
    if not toks:
        continue
    anchor = max(toks, key=lambda t: (g.eye.idf(t), len(t)))
    if per[anchor] >= PER:
        continue
    nid = g.add_node(s, tags=[anchor], source=world)
    g.nodes[nid]["importance"] = getattr(config, "WORLD_MIN_IMPORTANCE", 0.15)
    g.add_edge(nid, tok2node[anchor], length=getattr(config, "WORLD_EDGE_LENGTH", 0.8))
    have.add(s)
    per[anchor] += 1
    added += 1
    if added >= N:
        break
print(f"\n=== 进 {added} 条见闻：覆盖 {len(per)} 个概念，Top {per.most_common(5)} ===")
g.save()

print("\n=== 喂之后 ===")
B = [baseline() for _ in range(3)]
print(f"  基线 3 次：FAIL {[b['fail'] for b in B]}｜带概念词 {[b['hit'] for b in B]}"
      f"｜模板兜底 {[b['template'] for b in B]}")
R = reach()
hitA, hitB = st.median([a["hit"] for a in A]), st.median([b["hit"] for b in B])
keep = (not any(b["fail"] for b in B)) and R >= getattr(config, "WORLD_REACH_MIN", 0.5) \
    and hitB >= hitA - 1
print(f"\n=== 判据 ===\n  尺子 {R:.2f}（阈值 {getattr(config, 'WORLD_REACH_MIN', 0.5)}）"
      f"｜带概念词 {hitA} → {hitB}｜FAIL 合计 {sum(b['fail'] for b in B)}")
print(f"  结论：{'保留' if keep else '回滚'}")
if not keep:
    shutil.copy2(bk, "memory_graph.json")
    print(f"  已回滚到 {os.path.basename(bk)}")
json.dump({"A": A, "B": B, "reach": R, "added": added, "concepts": len(per), "keep": keep},
          io.open("corpus/feed_result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
