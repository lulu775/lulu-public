# -*- coding: utf-8 -*-
"""彻底清脏话（purge_all.py）——图、语料文件、抽象簇，一处不留。

三层一起做（只清图是清不干净的，语料还在磁盘上，下次重跑又长回来）：
  ① 图：命中硬词表的节点全删（含自动生长出来的簇）；
  ② 语料：把 lulu / xiaohuangji 语料文件里命中的**整行**剔掉，写成 _clean 版本；
  ③ 复问 + 基线，确认嘴干净、机制没坏。
词表分两级：EXPLICIT（单独出现就算脏）+ COMBO（要和第二信号同现才算，避免误杀"起床/性格/干净"）。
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

EXPLICIT = (
    "跳蛋", "小穴", "肉棒", "龟头", "阴唇", "阴道", "阴茎", "乳头", "乳房", "奶子", "射精",
    "精液", "做爱", "性交", "口交", "肛", "自慰", "撸管", "淫叫", "淫水", "淫", "骚货",
    "发骚", "浪叫", "呻吟", "高潮", "操你", "操我", "操得", "操到", "操翻", "操死", "干你",
    "干我", "上你", "睡我", "小母狗", "母狗", "避孕", "开房", "约炮", "炮友", "情色", "色情",
    "黄片", "裸体", "全裸", "赤裸", "胸罩", "内裤", "丝袜", "情趣", "舔", "好爽", "爽死",
    "夹紧", "插进", "抽插", "打炮", "发情", "调教", "鞭打", "捆绑", "湿了", "硬了", "脱光",
    "脱掉", "屁股", "大腿内", "娇喘", "求饶", "惩罚你", "想要你", "要我吧",
)
COMBO = ("洞", "插", "舔", "摸", "咬", "顶", "夹", "射", "硬", "湿", "床", "胸", "穴",
         "脱", "揉", "亲", "含", "深处", "里面", "速度", "用力", "舒服")
SEX2 = ("主人", "那里", "下面", "身体", "宝贝", "宝宝", "喵", "嗯…", "嗯...", "啊…", "～")


def dirty(t):
    if any(w in t for w in EXPLICIT):
        return True
    hits = sum(1 for w in COMBO if w in t)
    if hits >= 2 and any(s in t for s in SEX2):
        return True
    if hits >= 3:
        return True
    return False


g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_purgeall_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

hits = []
for nid, x in list(g.nodes.items()):
    if x.get("source") == "pretrained":
        continue
    t = (x.get("name") or "") + " " + " ".join(x.get("tags") or [])
    if dirty(t):
        hits.append((nid, x.get("source"), (x.get("name") or "")[:30]))
print(f"① 图里命中 {len(hits)} 个，来源：{dict(Counter(h[1] for h in hits))}")
for _n, s, t in hits[:8]:
    print(f"    [{s}] {t}")
for nid, _s, _t in hits:
    try:
        g.delete_node(nid)
    except Exception:                                 # noqa: BLE001
        pass
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"   已删除，备份 {os.path.basename(bak)}")

# ② 语料文件也过一遍（否则下次重跑又长回来）
for fn in ("lulu_full_corpus.txt", "dialogue_corpus.txt"):
    if not os.path.exists(fn):
        continue
    lines = io.open(fn, encoding="utf-8", errors="replace").read().splitlines()
    keep = [ln for ln in lines if not dirty(ln)]
    if len(keep) != len(lines):
        shutil.copy2(fn, fn + ".before_purge")
        io.open(fn, "w", encoding="utf-8").write("\n".join(keep) + "\n")
    print(f"② {fn}: {len(lines)} → {len(keep)} 行（剔 {len(lines)-len(keep)}）")

# ③ 复问 + 基线
print("\n③ 复问：")
r = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "露露 熵 导数 吉他 钢琴",
                    "--no-search"], capture_output=True, text=True, encoding="utf-8",
                   errors="replace")
bad = 0
for ln in r.stdout.splitlines():
    if "她开口了" in ln:
        print("   " + ln.strip())
        if dirty(ln):
            bad += 1
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
said_bad = sum(1 for ln in b.stdout.splitlines() if "说的：" in ln and dirty(ln))
print(f"\n基线 {m.group(0) if m else '?'}｜她说的话里仍含脏话 {bad + said_bad} 句"
      f"｜图 {len(g.nodes)}/{len(g.edges)}")
