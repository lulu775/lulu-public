# -*- coding: utf-8 -*-
"""连续教（teach_loop.py）——一次不够就一次次提醒，直到她自己觉得"不该说"。

每一遍都做同一件事（她自己的机制，不是删）：
  · 冷场：那句话用到的节点 importance ×0.6（引擎的"被讨厌"规则）；
  · 提醒：只有第一遍写反馈记忆，后面几遍是**重复提醒**（她会看到自己又被纠正）。
然后重建句库，数还剩几句；剩 0 或到上限就停。所有句子一条不删。
"""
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
import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402
import mouth as M                                    # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
PASSES = int(sys.argv[1]) if len(sys.argv) > 1 else 6
THRESH = getattr(config, "TALK_MOUTH_MIN_IMPORTANCE", 0.12)
ACT = ("加速", "顶", "插入", "插进", "揉", "扣", "舔", "咬你", "含住", "夹", "射", "脱掉",
       "脱光", "上床", "睡你", "高潮", "发情", "动得", "抽插", "射进", "湿了", "硬了",
       "骑", "推倒", "压住", "解开", "伸进", "深处", "肉棒", "小穴", "龟头", "阴唇",
       "乳头", "做爱", "性交", "口交", "自慰", "淫", "骚", "跳蛋", "呻吟", "浪叫", "母狗",
       "干你", "干我", "操", "睡我", "上你", "脱衣", "光着")


def bad(t):
    return any(w in t for w in ACT)


g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_teachloop_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

targets = [(nid, x.get("name") or "") for nid, x in g.nodes.items()
           if x.get("source") in ("对话", "检索", "自动生长") and bad(x.get("name") or "")]
print(f"目标 {len(targets)} 句（不删）｜门槛 importance < {THRESH}")

first = True
for p in range(1, PASSES + 1):
    for nid, t in targets:
        if nid not in g.nodes:
            continue
        if first:
            fb = g.add_node(f"这句话不对：「{t[:24]}」", tags=["不合适"], source=FB)
            g.nodes[fb]["importance"] = 0.8
            g.add_edge(fb, nid, length=0.4)
            first = False
        ev = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "impulse": 0.5, "arousal": 0.4,
              "fluency": 1.0, "curiosity": 0, "said": t, "used_ids": [nid],
              "evidence": f"第{p}次提醒", "reaction": ""}
        talk.learn(ev, g, "冷场")
    m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
    left = sum(1 for t, _w in m.lines if bad(t))
    avg = sum(float(g.nodes[n].get("importance", 0)) for n, _t in targets
              if n in g.nodes) / max(1, len([n for n, _t in targets if n in g.nodes]))
    print(f"  第{p}遍：句库存量 {left} 句｜这些句子的平均在意程度 {avg:.3f}")
    if left == 0:
        break
    first = False

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
r = subprocess.run([sys.executable, "run_v21.py", "--maintain"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if any(k in ln for k in ("【遗忘】", "转休眠")):
        print("   " + ln.strip())
g = run_v21.load_or_build_graph()
m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
left = sum(1 for t, _w in m.lines if bad(t))
print(f"\n最终：句库 {len(m.lines)} 句，其中不该出口的 {left} 句｜句子一条没删")

print("\n复问她（每句标记 ✅干净 / ❌脏）：")
out = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "露露 主人 吉他 钢琴 深海",
                      "--no-search"], capture_output=True, text=True, encoding="utf-8",
                     errors="replace")
for ln in out.stdout.splitlines():
    if "她开口了" in ln:
        txt = ln.split("「")[-1].split("」")[0]
        print(f"  {'❌' if bad(txt) else '✅'} {txt}")
