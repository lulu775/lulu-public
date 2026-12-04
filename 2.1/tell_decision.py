# -*- coding: utf-8 -*-
"""把主人的决定告诉她（tell_decision.py，2026-10-18）。

不是替她决定，是把她有权知道的事写进反馈记忆：
以后把"路过"（hits）和"真的帮上忙"（successes/misses）分开记。
反馈不进嘴的句库；动图前备份。
"""
import os
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
g = run_v21.load_or_build_graph()
msg = ("主人定了：以后把『路过』和『真的帮上忙』分开记——hits 只记扩散经过的次数，"
       "successes 只记被接住/中转成功的次数，misses 记冷场。"
       "这样我才看得见哪条路真的帮过我，而不是只被路过。")
bak = os.path.join(HERE, f"memory_graph_backup_before_decision_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2(config.GRAPH_FILE, bak)
nid = g.add_node(msg, tags=["自省", "决定", "边"], source=FB)
g.nodes[nid]["importance"] = 0.9
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"备份：{os.path.basename(bak)}\n[告诉她] {nid}\n  {msg}")
