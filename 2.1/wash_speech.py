# -*- coding: utf-8 -*-
"""清脏话（wash_speech.py）——她的嘴是从图里的记忆节点取句的，所以清图就是清嘴。

① 用一张硬词表扫全部节点（不看来源，除了 pretrained 结构名），命中即删；
② 把同一张表并进 config.CORPUS_BLOCK_WORDS（以后语料入库/句库构建都挡）；
③ 复问四个刺激 + 跑基线，确认她说的话干净、机制没坏。
"""
import io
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

HARD = ("跳蛋", "小穴", "肉棒", "龟头", "阴道", "阴茎", "乳头", "奶子", "射精", "精液",
        "做爱", "性交", "口交", "肛", "自慰", "撸管", "淫叫", "淫水", "骚货", "发骚",
        "浪叫", "呻吟", "高潮", "操你", "操我", "操得", "干我", "上你", "睡我", "小母狗",
        "母狗", "避孕", "开房", "约炮", "炮友", "情色", "色情", "黄片", "裸体", "全裸",
        "胸罩", "内裤", "丝袜", "情趣用品", "舔", "摸我", "好爽", "爽死", "夹紧", "插进",
        "抽插", "打炮", "发情", "欲望", "调教", "鞭打", "捆绑")

g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_washspeech_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

hits = []
for nid, x in list(g.nodes.items()):
    if x.get("source") == "pretrained":
        continue
    t = (x.get("name") or "") + " " + " ".join(x.get("tags") or [])
    w = next((h for h in HARD if h in t), None)
    if w:
        hits.append((nid, x.get("source"), w, (x.get("name") or "")[:34]))
print(f"① 命中 {len(hits)} 个节点，按来源：{dict(Counter(h[1] for h in hits))}")
for nid, src, w, t in hits[:10]:
    print(f"    [{src}/{w}] {t}")
for nid, _s, _w, _t in hits:
    try:
        g.delete_node(nid)
    except Exception:                                 # noqa: BLE001
        pass
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"   已删除并备份 {os.path.basename(bak)}")

with io.open("config.py", "a", encoding="utf-8") as f:
    f.write("\n# 清脏话补表（2026-10-17）：她答「吉他」时漏出「跳蛋惩罚」，词表再并一批\n"
            "CORPUS_BLOCK_WORDS = tuple(CORPUS_BLOCK_WORDS) + (\n    "
            + ", ".join('"%s"' % h for h in HARD) + ",\n)\n")

print("\n② 复问四个刺激：")
r = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "露露 熵 导数 吉他",
                    "--no-search"], capture_output=True, text=True, encoding="utf-8",
                   errors="replace")
for ln in r.stdout.splitlines():
    if "刺激：" in ln or "她开口了" in ln:
        print("   " + ln.strip())
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n③ 基线 {m.group(0) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")
