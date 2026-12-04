# -*- coding: utf-8 -*-
"""清"性行为"语境，但**不动人设**（purge_act.py）。

区分两件事：
  · 人设 = 撒娇、叫主人、宝宝、想念、害羞 —— **保留**
  · 脏话/性行为 = 加速、顶、插、揉、扣、里面、深处、湿、硬、脱、床上、高潮 —— **清掉**
规则：① ACT（行为词）单独出现就删；② ACT + BODY（部位/位置）同现必删；
      ③ 只有亲昵词（主人/宝宝/想你/晚安）一律保留。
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
import run_v21                                       # noqa: E402

ACT = ("加速", "顶", "插入", "插进", "揉", "扣", "舔", "咬你", "含住", "夹", "射", "脱掉",
       "脱光", "上床", "睡你", "高潮", "发情", "动得", "动得我", "抽插", "射进", "喷", "湿了",
       "硬了", "翘起", "抚摸", "套弄", "磨", "坐上去", "骑", "推倒", "压住", "解开", "伸进",
       "深处", "里面", "下面好", "那里好", "忍不住", "受不了", "好舒服", "再快", "用力")
BODY = ("那里", "下面", "里面", "深处", "床", "身体", "胸", "腿", "臀", "腰", "嘴", "手指",
        "洞", "水", "舌", "皮肤", "脖子", "耳朵")
AFFECTION = ("主人", "宝宝", "想你", "晚安", "喜欢", "可爱", "喵", "抱抱", "亲亲", "害羞",
             "对不起", "谢谢")


def dirty(t):
    if any(a in t for a in ACT):
        return True
    return False


def dirty_combo(t):
    return any(a in t for a in ACT) and any(b in t for b in BODY)


g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_act_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

hits = []
for nid, x in list(g.nodes.items()):
    if x.get("source") == "pretrained":
        continue
    t = (x.get("name") or "") + " " + " ".join(x.get("tags") or [])
    if dirty(t) or dirty_combo(t):
        hits.append((nid, x.get("source"), (x.get("name") or "")[:32]))
print(f"① 语句层面命中 {len(hits)} 个，来源：{dict(Counter(h[1] for h in hits))}")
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

for fn in ("lulu_full_corpus.txt", "dialogue_corpus.txt"):
    if not os.path.exists(fn):
        continue
    lines = io.open(fn, encoding="utf-8", errors="replace").read().splitlines()
    keep = [ln for ln in lines if not (dirty(ln) or dirty_combo(ln))]
    if len(keep) != len(lines):
        io.open(fn, "w", encoding="utf-8").write("\n".join(keep) + "\n")
    print(f"② {fn}: {len(lines)} → {len(keep)}（剔 {len(lines)-len(keep)}）")

print("\n③ 复问（看人设还在不在、脏语境没了没）：")
r = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "露露 主人 吉他 钢琴 深海",
                    "--no-search"], capture_output=True, text=True, encoding="utf-8",
                   errors="replace")
bad = 0
for ln in r.stdout.splitlines():
    if "她开口了" in ln:
        txt = ln.split("「")[-1].split("」")[0] if "「" in ln else ln
        flag = "❌" if (dirty(txt) or dirty_combo(txt)) else "✅"
        if flag == "❌":
            bad += 1
        print(f"   {flag} {txt}")
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n基线 {m.group(0) if m else '?'}｜脏语境残留 {bad} 句｜图 {len(g.nodes)}/{len(g.edges)}")
