# -*- coding: utf-8 -*-
"""收益尺子：刺激一个概念，看她的知识够不够得着。

量法（已验证，别再改回遍历 g.edges）：
  g.edges 是 **dict**，`for e in g.edges` 拿到的是键字符串，e[0]/e[1] 只是键的头两个字符——
  上一版就是这么把历次读数量成 0.00 的。这里只用三种 id 级操作：
    ① 知识节点的锚点从它自己的 tags 里取（建节点时写进去的概念名）；
    ② 锚点概念名 → 概念节点 id；
    ③ `g.get_edge(kid, cid)` 验证这条边真的存在；可达度 = 刺激该概念时，
       激活池（`{节点id: 能量}`）里出现**别的**知识节点的条数（排除它自己挂的那些）。
定义写死在这里，避免以后又自己骗自己。用法：python world_reach.py [抽样概念数]
"""
import os
import statistics as st
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
world = getattr(config, "SOURCE_WORLD", "见闻")
SRC = ("pretrained", "概念")

g = run_v21.load_or_build_graph()
kids = [nid for nid, x in g.nodes.items() if x.get("source") == world]
if not kids:
    sys.exit("图里没有知识节点（见闻），先入一批再测")

cname = {}
for nid, x in g.nodes.items():
    if x.get("source") in SRC:
        cname.setdefault((x.get("name") or "").strip(), nid)

bycon = {}
linked = 0
for kid in kids:
    cid = next((cname[t] for t in (g.nodes[kid].get("tags") or []) if t in cname), None)
    if cid is None:
        continue
    if g.get_edge(kid, cid):                          # 边真的在（不是"我以为挂了"）
        bycon.setdefault((cid, g.nodes[cid].get("name") or ""), set()).add(kid)
        linked += 1
if not bycon:
    sys.exit("知识没有挂在概念上（锚点错了），先修挂靠再测")
print(f"知识 {len(kids)} 条｜get_edge 验证挂上 {linked} 条｜涉及 {len(bycon)} 个概念")

kidset = set(kids)
rows = []
for (cid, nm), own in list(bycon.items())[:N]:
    pool = g.respond_pool(nm)
    rows.append((nm, len(pool), len([k for k in pool if k in kidset and k not in own])))
avg_pool = st.mean([r[1] for r in rows])
avg_got = st.mean([r[2] for r in rows])
for nm, ps, got in rows[:10]:
    print(f"  {nm:<10} 池子 {ps:>4}｜带出别的知识 {got}")
print(f"\n平均：池子 {avg_pool:.1f}｜相关见闻 {avg_got:.2f}"
      f"（阈值 {getattr(config, 'WORLD_REACH_MIN', 0.5)}）→ "
      f"{'够得着' if avg_got >= getattr(config, 'WORLD_REACH_MIN', 0.5) else '够不着（别上量）'}")
