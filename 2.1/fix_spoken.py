# -*- coding: utf-8 -*-
"""修复（fix_spoken.py）：概念词必须是她**真会说的**词。

病（§37 诊断）：吉他/钢琴的池子抽出的是 `办公室/评测/总结/学校/研究` 这类**拼装概念**，
而她 5,425 句自己说的话里几乎没有这些词 → 5,394 句死在第③关"没撞概念词"。
修法只用她自己的数据：**一个词是不是她会说 = 这词在她的句库里出现过几次**（df）。
排序改成两级：先"句库里真出现过 ≥2 次"的，再按 IDF 补足。
"""
import io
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

OLD = "        ranked = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:top_terms]"
NEW = """        # 概念词两级排序：**她在句库里真说过**的优先，其余按 IDF 补足。
        # 起因（§37）：吉他/钢琴抽出来的是「办公室/评测/总结」这类拼装概念，
        # 她 5,425 句自己说的话里几乎没这些词 → 5,394 句死在第③关"没撞概念词"。
        # 判据用她自己的语料频次，不是我的直觉。
        ranked = sorted(score.items(),
                        key=lambda kv: (0 if df.get(kv[0], 0) >= 2 else 1, -kv[1], kv[0]))[:top_terms]"""

src = io.open("mouth.py", encoding="utf-8").read()
if "两级排序" in src:
    print("[补丁] 已存在，跳过")
elif OLD not in src:
    print("[补丁] 找不到锚点，放弃")
    sys.exit(1)
else:
    io.open("mouth.py", "w", encoding="utf-8").write(src.replace(OLD, NEW, 1))
    print("[补丁] _query_terms：她在句库里说过的词优先当概念词")

import run_v21                                       # noqa: E402
import talk                                          # noqa: E402

g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_fixspoken_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)
m = talk._MOUTH
eye = g.eye

print("\n=== 复问（概念词 + 说不说话）===")
for s in ("吉他", "钢琴", "露露", "深海"):
    pool = g.respond_pool(s)
    items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in pool]
    terms = m._query_terms(items, 8, 10)
    got = m.speak(items)
    print(f"  「{s}」概念词 {terms[:5]}")
    print(f"      {'✅' if got else '❌'} {(got or {}).get('said', '（没说话）')[:44]}")

FB = getattr(__import__("config"), "SOURCE_FEEDBACK", "反馈")
note = ("我把抽概念词的规则改了：优先挑**我自己真说过的词**，不再只看罕见度。"
        "因为『办公室/评测/总结』这种我从来不说，把它们当概念等于把自己问哑。")
rid = g.add_node(note, tags=["自省", "修复"], source=FB)
g.nodes[rid]["importance"] = 0.9
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
mm = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
r = re.search(r"【读数】(.+)", b.stdout)
print(f"\n基线 {mm.group(0) if mm else '?'}")
print(r.group(1).strip() if r else "")
