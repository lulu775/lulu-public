# -*- coding: utf-8 -*-
"""
自适应机制 · 全链路整合入口（1.2 整合版）
================================================
一条龙：
  对话输入 → ①节点/链接自动演化(lifecycle)
           → ②语义聚类(归堆成簇)
           → ③激活扩散(点火传播)
           → ④注意力(方向盘转向)
           → ⑤遗忘(衰减/休眠/复习复活)
           → ⑥面板(HTML 可视化)
           → ⑦对话输出(把记忆说成人话)
           → ⑧全链路自检

用法：
  python main.py            # 跑默认剧情全链路
  python main.py --desktop  # 面板额外生成一份到桌面
  python main.py --quiet    # 只打印阶段摘要与自检结果
"""
import argparse
import json
import os
import shutil
import sys

import config

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)  # 统一工作目录，保证所有相对路径落在本目录
sys.path.insert(0, HERE)


def phase1_evolve(story=None):
    """① 节点/链接生命周期演化：喂对话输入，自动出生/回流/整合/分裂/剪枝，导出 demo_lifecycle.json"""
    from lifecycle import LifecycleGraph, STORY
    g = LifecycleGraph()
    for text, tags in (story if story is not None else STORY):
        g.feed(text, tags)
    g.export("demo_lifecycle.json")
    print(f"[① 演化] 输入 {g.t} 轮 -> 节点 {len(g.nodes)} 个, 链接 {len(g.links)} 条")
    return g


def phase2_cluster():
    """② 语义聚类：以演化产物为种子图，叶子归堆生成簇节点，导出 demo_cluster.json"""
    from knowledge_graph import KnowledgeGraph
    from semantic_cluster import ClusterEngine
    g = KnowledgeGraph("demo_lifecycle.json")
    engine = ClusterEngine(g, threshold=config.CLUSTER_THRESHOLD)
    clusters = engine.run()
    g.path = "demo_cluster.json"
    g.save()
    print(f"[② 聚类] 簇 {len(clusters)} 个, 节点 {len(g.nodes)} 个, 边 {len(g.edges)} 条 -> demo_cluster.json")
    return g, clusters


def _pick_leaf(sa, tag):
    """按标签挑一个 leaf 节点做点火点"""
    for n in sa.nodes.values():
        if n["type"] == "leaf" and tag in n.get("tags", []):
            return n["id"]
    for n in sa.nodes.values():
        if n["type"] == "leaf":
            return n["id"]
    return None


def phase3_spread(quiet=False):
    """③ 激活扩散：从直播话题点火，看能量沿图衰减传播"""
    from spread import SpreadingActivation
    sa = SpreadingActivation("demo_cluster.json", threshold=config.ATTN_THRESHOLD)
    start = _pick_leaf(sa, "直播")
    if start is None:
        print("[③ 传播] 无可点火节点，跳过")
        return None
    act, history = sa.fire(start)
    cluster_live = [nid for nid in act if sa.nodes[nid]["type"] == "cluster"]
    if not quiet:
        print(f"[③ 传播] 点火[{sa.nodes[start]['name']}] -> 激活 {len(act)} 节点 (簇 {len(cluster_live)} 个)")
        for nid, e in sorted(act.items(), key=lambda x: -x[1])[:6]:
            print(f"          {sa.nodes[nid]['name'][:22]:<24} {sa.nodes[nid]['type']:<7} 能量={e}")
    return {"activated": act, "start": start}


def phase4_attention(quiet=False):
    """④ 注意力：无注意力漏电 vs query 按住 vs 方向盘转向"""
    from attention import AttentionSpreading
    at = AttentionSpreading("demo_cluster.json", threshold=config.ATTN_THRESHOLD)
    start = _pick_leaf(at, "直播")
    if start is None:
        print("[④ 注意力] 无可点火节点，跳过")
        return None
    act_none, *_ = at.fire(start, query=None, min_rel=0.0, soft=False)
    act_live, _, attn_live, _ = at.fire(start, query="直播", min_rel=0.5, soft=True)
    act_draw, *_ = at.fire(start, query="画图", min_rel=0.5, soft=True)
    if not quiet:
        print(f"[④ 注意力] 无注意力激活 {len(act_none)} | query=直播 激活 {len(act_live)} | query=画图 激活 {len(act_draw)}")
        print(f"          注意力把传播从 {len(act_none)} 个节点按住到 {len(act_live)} 个(直播簇)")
        draw_names = [at.nodes[i]["name"][:10] for i in act_draw][:5]
        print(f"          方向盘转向'画图': {draw_names}")
    return {"none": act_none, "live": act_live, "draw": act_draw}


def phase5_forget(quiet=False):
    """⑤ 遗忘：临时副本上快进 60 天（≈2 个半衰期），演示休眠与复习复活"""
    from forget import ForgettingCurve
    tmp = "demo_forget_tmp.json"
    shutil.copy("demo_cluster.json", tmp)
    fc = ForgettingCurve(tmp, half_life_days=30.0)
    rep = fc.simulate_days(60)
    dormant = rep["dormant"]
    revived = 0
    if dormant:
        fc.recall(next(n["id"] for n in fc._load()["nodes"] if n.get("status") == "dormant"))
        revived = 1
    os.remove(tmp)
    if not quiet:
        print(f"[⑤ 遗忘] 快进60天 -> 休眠 {len(dormant)} 节点, 复习复活 {revived} 个")
    return {"dormant": len(dormant), "revived": revived}


def phase6_panel(to_desktop=False):
    """⑥ 生成语义记忆面板 HTML"""
    from build_panel import build_panel
    out = build_panel("demo_cluster.json",
                      out_desktop=os.path.join(os.path.expanduser("~"), "Desktop", "重要节点框架面板.html") if to_desktop else None,
                      out_workspace="重要节点框架面板.html")
    print(f"[⑥ 面板] 已生成 {len(out)} 份: {out}")
    return out


def phase7_respond(quiet=False):
    """⑦ 对话输出：输入对话 -> 注意力检索激活记忆 -> 规则组装自然语言回复"""
    from respond import demo as respond_demo
    return respond_demo()


def phase8_check(quiet=False):
    """⑦ 全链路自检：结构完整 + 机制可触发"""
    from test_pipeline import run_checks
    ok = run_checks(quiet=quiet)
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desktop", action="store_true", help="面板额外生成一份到桌面")
    ap.add_argument("--quiet", action="store_true", help="只打印阶段摘要与自检结果")
    args = ap.parse_args()

    print("=" * 50)
    print("自适应机制 · 全链路整合 (1.2)")
    print("=" * 50)

    phase1_evolve()
    phase2_cluster()
    phase3_spread(quiet=args.quiet)
    phase4_attention(quiet=args.quiet)
    phase5_forget(quiet=args.quiet)
    phase6_panel(to_desktop=args.desktop)
    phase7_respond(quiet=args.quiet)
    ok = phase8_check(quiet=args.quiet)

    print("=" * 50)
    print("全链路完成:", "[OK] 自检通过" if ok else "[FAIL] 自检存在 FAIL，见上方明细")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
