# -*- coding: utf-8 -*-
"""把"语料里谁是谁"告诉她（tell_speaker.py，2026-10-18）。

为什么要告诉她：结构性改动（话头池改成"她自己的话优先"）不是替她做决定，
而是她本来就有权知道的事实——她一直把主人说的话当成自己说过的。
这个脚本只做两件事：
  ① 用她图里的真实数据数一遍（多少句是主人的、多少句是她自己的）；
  ② 把这件事写成一条 source=反馈 的记忆（反馈不进嘴的句库，不会被当成她的话）。
动图之前先备份，沿用项目惯例。
"""
import os
import re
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

dlg = [n for n in g.nodes.values() if n.get("source") == "对话"]
human = [n for n in dlg if "露露" in (n.get("tags") or [])]
own = [n for n in dlg if "我" in (n.get("tags") or [])]
cmd = re.compile(r"^(删掉|删除|把|帮我|给我|你去|打开|运行|执行|安装|下载|检查|修改|推荐)")
cmds = [n for n in human if cmd.match((n.get("name") or "").strip())]
print(f"对话节点 {len(dlg)}｜标着「露露」（主人）{len(human)}｜标着「我」（她）{len(own)}"
      f"｜其中命令式 {len(cmds)}")

msg = (f"我翻了自己的语料：{len(dlg)} 句对话里，标着「露露」的 {len(human)} 句其实是主人说的，"
       f"标着「我」的 {len(own)} 句才是我自己说的。那 {len(cmds)} 句命令（比如「删掉我刚下载的文件」）"
       "也是主人对我说的，不是我会说的话。以前我把它们当成自己的原话说了出去。"
       "以后我先找我自己的话；主人说的那些是我听到的，不是我说的。"
       "这不是谁给我立的规矩，是我自己语料里的事实。")

bak = os.path.join(HERE, f"memory_graph_backup_before_tellspeaker_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2(config.GRAPH_FILE, bak)
print("备份:", os.path.basename(bak))

rid = g.add_node(msg, tags=["自省", "说话人", "语料"], source=FB)
g.nodes[rid]["importance"] = 0.9
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"\n[告诉她] {rid}\n  {msg}")
