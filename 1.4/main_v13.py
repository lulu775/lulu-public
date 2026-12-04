# -*- coding: utf-8 -*-
"""
自适应认知机制 v1.3 · 完整剧情演示
===================================
从一张小图出发，跑通整条节点自组织链路：
  ① 自发响应点火 → ② 边=弹簧扩散 → ③ 中继器生长/学习/退役
  → ④ 新概念入网 → ⑤ 聚合反应
"""
import os
from relay_cognition import RelayCognition


def build_demo_graph():
    """建一张小知识图：直播簇 / 画图簇 / 框架簇（簇内短链；簇间无直连=差距过大）"""
    path = "demo_v13_graph.json"
    if os.path.exists(path):
        os.remove(path)
    g = RelayCognition(path)

    # --- 直播簇 ---
    z1 = g.add_node("经常在直播间发弹幕", tags=["直播", "弹幕"], source="对话")
    z2 = g.add_node("关注了好多主播", tags=["直播", "主播"], source="对话")
    zc = g.add_node("直播簇", ntype="cluster", tags=["直播"], source="聚类")
    # --- 画图簇 ---
    h1 = g.add_node("喜欢画图展示想法", tags=["画图", "绘画"], source="对话")
    h2 = g.add_node("想学点绘画技巧", tags=["画图", "绘画"], source="对话")
    hc = g.add_node("画图簇", ntype="cluster", tags=["画图"], source="聚类")
    # --- 框架簇 ---
    f1 = g.add_node("讨论注意力机制", tags=["框架", "注意力"], source="对话")
    f2 = g.add_node("研究语义聚类", tags=["框架", "聚类"], source="对话")
    fc = g.add_node("框架簇", ntype="cluster", tags=["框架"], source="聚类")

    # 簇内：短链（关联强，信号传得远）
    g.add_edge(z1, z2, length=0.6)
    g.add_edge(z1, zc, length=0.5)
    g.add_edge(z2, zc, length=0.6)
    g.add_edge(h1, h2, length=0.6)
    g.add_edge(h1, hc, length=0.5)
    g.add_edge(h2, hc, length=0.6)
    g.add_edge(f1, f2, length=0.6)
    g.add_edge(f1, fc, length=0.5)
    g.add_edge(f2, fc, length=0.6)

    # 簇间：故意不建直连边 —— 代表"相关性差距过大"，等混合刺激时自动长中继器
    g.save()
    return g


def show_graph(g, title):
    print(f"\n--- {title} ---")
    for n in g.nodes.values():
        tag = "中继" if n["type"] == "relay" else n["type"]
        extra = f"  中间值={n['relay_value']} 中转{n['relay_hits']}次" if n["type"] == "relay" else ""
        print(f"  {n['id'][:8]} [{tag:<5}] {n['name'][:18]:<20} 重要性{n['importance']:.2f}{extra}")
    for e in g.edges.values():
        a = g.nodes[e["source_id"]]["name"][:8]
        b = g.nodes[e["target_id"]]["name"][:8]
        print(f"    {a} <-{e['length']}-> {b}")


def main():
    print("=" * 66)
    print("自适应认知机制 v1.3 · 完整剧情演示")
    print("=" * 66)

    g = build_demo_graph()
    show_graph(g, "初始图")

    # ---------- 剧情1：单簇刺激 → 自发响应 + 扩散 ----------
    print("\n\n########## 剧情1：刺激「直播」 ##########")
    reply, act, log, pool = g.feed("直播")
    print(f"  点火池(自发响应): {[g.nodes[k]['name'][:8] for k in pool]}")
    print(f"  激活: {[(g.nodes[k]['name'][:10], round(v,3)) for k, v in sorted(act.items(), key=lambda x:-x[1])]}")
    print(f"  => {reply}")

    # ---------- 剧情2：另一个簇 ----------
    print("\n\n########## 剧情2：刺激「画图」 ##########")
    reply, act, log, pool = g.feed("画图")
    print(f"  点火池: {[g.nodes[k]['name'][:8] for k in pool]}")
    print(f"  激活: {[(g.nodes[k]['name'][:10], round(v,3)) for k, v in sorted(act.items(), key=lambda x:-x[1])]}")
    print(f"  => {reply}")

    # ---------- 剧情3：混合刺激 → 两簇同时点燃，无直连 → 中继器生长 ----------
    print("\n\n########## 剧情3：混合刺激「直播 画图」 ##########")
    print("  -> 直播簇、画图簇同时被点燃，但簇间无直连（差距过大）")
    reply, act, log, pool = g.feed("直播 画图")
    for ev in g.events:
        print("  " + ev)
    print(f"  => {reply}")
    show_graph(g, "混合刺激后")

    # ---------- 剧情4：反复混合刺激 → 中继器学习 + 直连缩短 → 功成身退 ----------
    print("\n\n########## 剧情4：反复混合刺激，中继器学习、成桥、功成身退 ##########")
    zc = [n["id"] for n in g.nodes.values() if n["name"] == "直播簇"][0]
    hc = [n["id"] for n in g.nodes.values() if n["name"] == "画图簇"][0]
    for i in range(7):
        reply, act, log, pool = g.feed("直播 画图")
        relay_alive = any(n["type"] == "relay" for n in g.nodes.values())
        edge = g.get_edge(zc, hc)
        edge_s = f"直连边长={edge['length']}" if edge else "无直连"
        relays = [n for n in g.nodes.values() if n["type"] == "relay"]
        r_s = ""
        for r in relays:
            r_s += f" | 中继{r['id'][:8]} 中间值{r['relay_value']} 中转{r['relay_hits']}次"
        print(f"  第{i+1}轮: {edge_s}{r_s}")
    show_graph(g, "反复强化后")
    print("  （若中继器已被回收、两簇之间出现直连边 -> 功成身退验证成功）")

    # ---------- 剧情4b：中继器闲置 → 衰老回收（用一张新图，避免被强化路径干扰） ----------
    print("\n\n########## 剧情4b：中继器闲置无人借道 → 衰老回收 ##########")
    print("  -> 先长出一座桥，然后一直聊别的（框架），桥长期没人走")
    g2 = build_demo_graph()
    g2.feed("直播 画图")   # 长出中继器
    relays = [n for n in g2.nodes.values() if n["type"] == "relay"]
    print(f"  桥已长出: {relays[0]['id'][:8]} (中间值{relays[0]['relay_value']})，之后只聊「框架」5轮")
    for i in range(5):
        g2.feed("框架")
    relay_alive2 = any(n["type"] == "relay" for n in g2.nodes.values())
    print(f"  5轮后中继器存活: {relay_alive2}")
    if not relay_alive2:
        print("  [OK] 中继器长期闲置 → 衰老回收，验证成功")
    print("  （事件日志里应有一条 [中继-闲置] ... 衰老回收）")
    print("  [最近事件]")
    for ev in g2.events:
        if "中继" in ev or "输入" in ev:
            print("  " + ev)

    # ---------- 剧情5：全新概念 → 新概念入网 ----------
    print("\n\n########## 剧情5：全新概念「烘焙」 ##########")
    print("  -> 所有节点响应不足，应触发新概念入网 + 弱边挂靠")
    reply, act, log, pool = g.feed("烘焙")
    for ev in g.events:
        print("  " + ev)
    print(f"  => {reply}")
    show_graph(g, "新概念入网后")

    # ---------- 剧情6：再提「烘焙」→ 新节点被激活，弱挂靠转正 ----------
    print("\n\n########## 剧情6：再提「烘焙」→ 新节点被激活，弱挂靠转正 ##########")
    reply, act, log, pool = g.feed("烘焙")
    print(f"  点火池: {[g.nodes[k]['name'][:8] for k in pool]}")
    print(f"  激活: {[(g.nodes[k]['name'][:10], round(v,3)) for k, v in sorted(act.items(), key=lambda x:-x[1])]}")
    print(f"  => {reply}")

    print("\n\n" + "=" * 66)
    print("剧情跑完，图已落盘 demo_v13_graph.json")
    print("=" * 66)


if __name__ == "__main__":
    main()
