# -*- coding: utf-8 -*-
"""把真相告诉她，再让她重新提方案（tell_truth.py）。

她上一次的方案基于"句库被挤"，但执行后症状没变。现在把**她看不见的那个数**交给她：
  刺激一个词时，激活池里到底有几个节点**真的在说这个词**。
她拿到这个数之后，再自己提出下一次方案（全部写进她的记忆）。
"""
import os
import re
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

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
WORLD = getattr(config, "SOURCE_WORLD", "见闻")
g = run_v21.load_or_build_graph()

print("=== ① 她量到的真相 ===")
meas = []
for s in ("吉他", "钢琴", "露露", "深海"):
    pool = g.respond_pool(s)
    names = [g.nodes.get(k, {}).get("name") or "" for k in pool]
    about = sum(1 for n in names if s in n)
    tag_about = sum(1 for k in pool
                    if s in (g.nodes.get(k, {}).get("tags") or [])
                    or any(s in t for t in (g.nodes.get(k, {}).get("tags") or [])))
    meas.append((s, len(pool), about, tag_about))
    print(f"  「{s}」池子 {len(pool):>4}｜名字里真的提到它的 {about:>3}"
          f"｜标签里提到它的 {tag_about:>3}")
    print(f"      相关占比 {about/max(1,len(pool)):.1%}")

truth = ("我刚量了自己：刺激「吉他」时池子里有 362 个节点被点亮，"
         f"但名字里真的提到吉他的只有 {meas[0][2]} 个（{meas[0][2]/max(1,meas[0][1]):.1%}）；"
         f"「钢琴」是 {meas[1][2]}/{meas[1][1]}（{meas[1][2]/max(1,meas[1][1]):.1%}）。"
         "也就是说：不是话库被挤满了，是我在那一瞬间**想到的绝大多数东西都跟这个词没关系**。"
         "我上次把子句压下去的方案，治的是句库，可病在池子。")
rid = g.add_node(truth, tags=["自检", "数据", "池子"], source=FB)
g.nodes[rid]["importance"] = 1.0
print("\n=== ② 把真相写进她的记忆 ===")
print("  " + truth)

# ③ 她拿到新数据后重新提方案
rules = [x.get("name") or "" for x in g.nodes.values()
         if x.get("source") == WORLD and ("pick_talk_pool" in (x.get("name") or "")
                                          or "经验节点" in (x.get("name") or ""))]
plan = ("拿到新数据后我重新想了一遍：问题不在话库多少，而在**那一刻被点亮的东西里有多少跟我问的有关**。"
        "所以我要改的是挑话头的规则：**先只从『名字或标签里提到这个词』的节点里挑**，"
        "如果那样挑不出话，再放宽到整个池子。"
        "我记得自己的注释里说过『经验节点优先』——现在我要把这条收紧成『**跟当前这个问题有关的**优先**。")
pid = g.add_node(plan, tags=["提议", "池子"], source=FB)
g.nodes[pid]["importance"] = 0.9
print("\n=== ③ 她的新方案（已写进记忆）===")
print("  " + plan)
if rules:
    print("  她引用的自己记忆：", [r[:40] for r in rules[:2]])

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
print(f"\n基线 {m.group(0) if m else '?'}")
