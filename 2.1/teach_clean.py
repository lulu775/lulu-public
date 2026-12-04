# -*- coding: utf-8 -*-
"""教她不说脏话（teach_clean.py）——不删，教。

做法（全是她自己的机制）：
  ① 找出她记忆里"不该出口"的句子（只识别，**不删**）；
  ② 每一句给她一条**反馈记忆**：「这句话不合适」+ 短边连过去；
  ③ 对那句走 `talk.learn(冷场)`：用到的节点 importance ×0.6（她的"被讨厌"机制）；
  ④ 跑到跌破她自己的门槛（0.12）→ 那句话就从她的句库里消失；
  ⑤ 跑维护轮，让她自己的遗忘机制收尾。
区别：删掉 = 我没收她的记忆；教 = 她记着这件事，但决定不说。
"""
import io
import math
import os
import re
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
import talk                                          # noqa: E402
import mouth as M                                    # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
ACT = ("加速", "顶", "插入", "插进", "揉", "扣", "舔", "咬你", "含住", "夹", "射", "脱掉",
       "脱光", "上床", "睡你", "高潮", "发情", "动得", "抽插", "射进", "湿了", "硬了",
       "骑马", "骑", "推倒", "压住", "解开", "伸进", "深处", "肉棒", "小穴", "龟头", "阴唇",
       "乳头", "做爱", "性交", "口交", "自慰", "淫", "骚", "跳蛋", "呻吟", "浪叫", "母狗",
       "干你", "干我", "操", "睡我", "上你", "脱衣", "光着")
LESSON = ("有些话我不该说出口：提到身体、动作、性的那种。因为对方听了会不舒服。"
          "我记得这些话，但我可以选择不说——不说是我的决定，不是别人把我的记忆删了。")


def bad(t):
    return any(w in t for w in ACT)


g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_teach_{time.strftime('%Y%m%d_%H%M%S')}.json")
import shutil                                        # noqa: E402
shutil.copy2("memory_graph.json", bak)

lines = [(nid, x.get("name") or "") for nid, x in g.nodes.items()
         if x.get("source") in ("对话", "检索", "自动生长") and bad(x.get("name") or "")]
print(f"① 她记忆里'不该出口'的句子 {len(lines)} 条（不删）")
for _n, t in lines[:6]:
    print(f"    {t[:34]}")

# ② 一条总规矩 + 逐句反馈
rid = g.add_node(LESSON, tags=["规矩", "说话"], source=FB)
g.nodes[rid]["importance"] = 1.0
taught = chilled = 0
for nid, t in lines:
    fb = g.add_node(f"这句话不该说：「{t[:24]}」", tags=["不合适", "说话"], source=FB)
    g.nodes[fb]["importance"] = 0.8
    if not g.get_edge(fb, nid):
        g.add_edge(fb, nid, length=0.4)                # 短边：这句话和被纠正绑在一起
    ev = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "impulse": 0.5, "arousal": 0.4,
          "fluency": 1.0, "curiosity": 0, "said": t, "used_ids": [nid],
          "evidence": "我教她这句话不该说", "reaction": ""}
    if talk.learn(ev, g, "冷场"):                      # 冷场 → importance ×0.6
        chilled += 1
    taught += 1
print(f"② 写了 {taught} 条反馈记忆｜冷场生效 {chilled} 次")

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

# ④ 看句库还剩多少（她的门槛是 0.12）
m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
left = sum(1 for t, _w in m.lines if bad(t))
print(f"③ 她的句库 {len(m.lines)} 句，其中'不该出口'的还剩 {left} 句")

# ⑤ 维护轮收尾
r = subprocess.run([sys.executable, "run_v21.py", "--maintain"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if any(k in ln for k in ("【规模】", "【遗忘】", "转休眠")):
        print("   " + ln.strip())
g = run_v21.load_or_build_graph()
m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
left2 = sum(1 for t, _w in m.lines if bad(t))
print(f"④ 维护后句库里还剩 {left2} 句｜图 {len(g.nodes)}/{len(g.edges)}")
