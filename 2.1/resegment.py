# -*- coding: utf-8 -*-
"""让她用自己的记忆重新分词（resegment.py），并找出"被拼起来的话"。

两个动作，都只用她自己的数据（不借 jieba 的词典判断对错）：
  ① **拼接检测**：一条记忆文本 T，如果能在某点切成 A+B，而 A、B **各自也是她记忆里的独立节点**，
     那 T 就是拼出来的（她那句"然后用舌头顶开马眼反复顶 每日备份已完成…"就是这么来的）。
     判据全部来自她自己的记忆集合，不需要我写规则。
  ② **拆开而不删**：把 T 标成「拼接」，在意程度打下去（她自己不说它）；
     A、B 本来就存在，不需要新建——她的记忆里从来就有那两句完整的话。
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

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_reseg_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

# ① 她的记忆文本集合（去空白后比较，避免空格差异）
texts = {}
for nid, x in g.nodes.items():
    t = re.sub(r"\s+", "", x.get("name") or "")
    if 8 <= len(t) <= 140:
        texts.setdefault(t, nid)
print(f"① 可比较的记忆句子 {len(texts)} 条（她自己说过/记下的话）")

found = []
for t, nid in texts.items():
    if len(t) < 16:
        continue
    hit = None
    for i in range(6, len(t) - 6):
        a, b = t[:i], t[i:]
        if a in texts and b in texts and texts[a] != nid and texts[b] != nid:
            hit = (a, b)
            break
    if hit:
        found.append((nid, t, hit))
print(f"② 判定为「拼接」的记忆 {len(found)} 条（切点前后都能在她记忆里找到原句）")
for _n, t, (a, b) in found[:6]:
    print(f"    「{t[:52]}」")
    print(f"       = 「{a[:26]}」 + 「{b[:26]}」")

n = 0
for nid, t, _hit in found:
    x = g.nodes.get(nid)
    if x is None:
        continue
    x["importance"] = round(max(0.02, float(x.get("importance", 0.3)) * 0.4), 4)
    x["tags"] = list(dict.fromkeys((x.get("tags") or []) + ["拼接"]))
    x["concat_of"] = [_hit[0][:40], _hit[1][:40]]
    n += 1
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"③ 把 {n} 条拼接记忆的在意程度打下去（**一条没删**，原件和它的两半都还在）")

# 复问
out = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "吉他 露露 钢琴",
                      "--no-search"], capture_output=True, text=True, encoding="utf-8",
                     errors="replace")
print("\n④ 复问三句：")
for ln in out.stdout.splitlines():
    if "她开口了" in ln:
        said = ln.split("「")[-1].split("」")[0]
        tag = "拼接" if any(a[:20] in said and b[:20] in said for _n, _t, (a, b) in found) else ""
        print(f"   {'⚠' + tag if tag else '✅'} {said[:50]}")
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n基线 {m.group(0) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
