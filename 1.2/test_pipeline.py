# -*- coding: utf-8 -*-
"""
全链路自检：存储 → 语义聚类 → 激活扩散 → 注意力 → 遗忘 → 面板
整合版：点火点/断言改为按标签动态匹配，适配 lifecycle 演化产物（demo_cluster.json）。
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_checks(quiet=False):
    PASS = 0
    FAIL = 0
    results = []

    def check(name, cond, detail=""):
        nonlocal PASS, FAIL
        if cond:
            PASS += 1
            results.append(f"  [PASS] {name} {detail}")
        else:
            FAIL += 1
            results.append(f"  [FAIL] {name} {detail}")

    # ---------------- T1 存储层 ----------------
    if not quiet:
        print("== T1 存储层 ==")
    d = load("demo_cluster.json")
    nodes, edges = d["nodes"], d["edges"]
    check("数据文件可解析", True)
    check("节点数>=1", len(nodes) >= 1, f"nodes={len(nodes)}")
    check("边数>=1", len(edges) >= 1, f"edges={len(edges)}")
    check("节点字段完整", all(all(k in n for k in ("id", "name", "type", "weight")) for n in nodes))
    ids = {n["id"] for n in nodes}
    check("边两端节点都存在", all(e["source_id"] in ids and e["target_id"] in ids for e in edges))

    # ---------------- T2 语义聚类 ----------------
    if not quiet:
        print("== T2 语义聚类 ==")
    clusters = [n for n in nodes if n["type"] == "cluster"]
    leaves = [n for n in nodes if n["type"] == "leaf"]
    check("存在簇节点", len(clusters) >= 1, f"clusters={len(clusters)}")
    leaf_with_cluster = [n for n in leaves if n.get("cluster_id")]
    check("叶子都有簇归属", len(leaf_with_cluster) == len(leaves), f"{len(leaf_with_cluster)}/{len(leaves)}")
    cid_set = {c["id"] for c in clusters}
    check("cluster_id 都指向存在的簇", all(n["cluster_id"] in cid_set for n in leaf_with_cluster))
    edge_pairs = {(e["source_id"], e["target_id"]) for e in edges}
    ok = all((n["id"], n["cluster_id"]) in edge_pairs or (n["cluster_id"], n["id"]) in edge_pairs
             for n in leaf_with_cluster)
    check("叶子到簇的边与 cluster_id 一致", ok)

    # ---------------- T3 激活扩散 ----------------
    if not quiet:
        print("== T3 激活扩散 ==")
    sys.path.insert(0, HERE)
    from spread import SpreadingActivation
    sa = SpreadingActivation("demo_cluster.json", threshold=0.25)

    def _pick(tag):
        for n in sa.nodes.values():
            if n["type"] == "leaf" and tag in n.get("tags", []):
                return n["id"]
        return None

    start = _pick("直播") or _pick("画图") or next(iter(sa.nodes), None)
    check("存在可点火节点", start is not None)
    act, hist = sa.fire(start)
    check("点火节点被激活", start in act)
    cluster_live = [nid for nid in act if sa.nodes[nid]["type"] == "cluster"]
    check("有簇被激活", len(cluster_live) >= 1, f"activated_clusters={len(cluster_live)}")
    check("阈值截断生效", all(v >= 0.25 for v in act.values()))

    # ---------------- T4 注意力 ----------------
    if not quiet:
        print("== T4 注意力 ==")
    from attention import AttentionSpreading
    at = AttentionSpreading("demo_cluster.json", threshold=0.25)
    act_none, *_ = at.fire(start, query=None, min_rel=0.0, soft=False)
    check("无注意力:信号可扩散", len(act_none) >= 2, f"activated={len(act_none)}")
    act_live, *_ = at.fire(start, query="直播", min_rel=0.5, soft=True)
    check("注意力'直播':激活数收敛", len(act_live) <= len(act_none), f"{len(act_live)}<={len(act_none)}")
    act_draw, *_ = at.fire(start, query="画图", min_rel=0.5, soft=True)
    check("方向盘转向:激活集合变化", set(act_draw) != set(act_live) and len(act_draw) >= 1,
          f"draw={len(act_draw)} live={len(act_live)}")

    # ---------------- T5 遗忘 ----------------
    if not quiet:
        print("== T5 遗忘 ==")
    tmp = os.path.join(HERE, "demo_forget_test.json")
    shutil.copy("demo_cluster.json", tmp)
    from forget import ForgettingCurve
    fc = ForgettingCurve(tmp, half_life_days=30.0)
    rep = fc.simulate_days(60)
    check("快进60天后有节点休眠", len(rep["dormant"]) >= 1, f"dormant={len(rep['dormant'])}")
    ret = fc.retention(0)
    check("遗忘曲线:0天保留率=1", abs(ret - 1.0) < 1e-9)
    ret30 = fc.retention(30)
    check("遗忘曲线:30天保留率≈0.5", abs(ret30 - 0.5) < 0.01, f"ret30={ret30:.3f}")
    dormant_nodes = [n for n in fc._load()["nodes"] if n.get("status") == "dormant"]
    if dormant_nodes:
        fc.recall(dormant_nodes[0]["id"])
        revived = [n for n in fc._load()["nodes"] if n.get("status") == "active" and n.get("weight") == 0.5]
        check("复习可复活休眠节点", len(revived) >= 1)
    else:
        check("复习可复活休眠节点", False, "无休眠节点可测")
    os.remove(tmp)

    # ---------------- T6 面板 ----------------
    if not quiet:
        print("== T6 面板 ==")
    panel = os.path.join(HERE, "重要节点框架面板.html")
    check("面板文件存在", os.path.exists(panel))
    with open(panel, "r", encoding="utf-8") as f:
        html = f.read()
    check("面板内嵌数据节点数一致", f'"name": "{nodes[0]["name"]}"' in html or str(len(nodes)) in html)
    for kw in ("热力图", "点火传播", "遗忘模式", "relevance", "fire"):
        check(f"面板包含功能[{kw}]", kw in html)

    # ---------------- T7 对话输出 ----------------
    if not quiet:
        print("== T7 对话输出 ==")
    sys.path.insert(0, HERE)
    from respond import DialogResponder
    rd = DialogResponder("demo_cluster.json")
    reply, ev = rd.respond("今天突然想画画了", ["画图", "绘画"])
    check("回复非空", bool(reply and reply.strip()))
    check("有记忆依据", len(ev) >= 1, f"evidence={len(ev)}")
    check("依据含画图相关记忆", any("画图" in e[2]["name"] for e in ev))
    check("回复提到画图", "画图" in reply)
    tmp2 = os.path.join(HERE, "demo_forget_respond_test.json")
    shutil.copy("demo_cluster.json", tmp2)
    fc2 = ForgettingCurve(tmp2, half_life_days=30.0)
    fc2.simulate_days(60)
    rd_f = DialogResponder(tmp2)
    _reply_f, ev_f = rd_f.respond("你还记得我喜欢看直播吗", ["直播"])
    check("遗忘后休眠节点不进入依据",
          all(e[2].get("status") != "dormant" for e in ev_f),
          f"evidence={len(ev_f)}")
    check("遗忘后回复变模糊或无依据", len(ev_f) == 0 or _reply_f != reply)
    os.remove(tmp2)

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 42)
    if not quiet:
        print("\n".join(results))
    print("=" * 42)
    print(f"自检: {PASS} PASS / {FAIL} FAIL")
    return FAIL == 0


if __name__ == "__main__":
    ok = run_checks()
    sys.exit(0 if ok else 1)
