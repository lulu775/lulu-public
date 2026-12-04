# -*- coding: utf-8 -*-
"""
维护轮 + 引擎新机制的专项回归（_test_maintenance.py）
====================================================
用法：python _test_maintenance.py

全部在临时小图上跑（临时目录里建 demo 图，跑完删掉），**不碰 memory_graph.json**。
覆盖：relay_gap 自适应 / 遗忘衰减 / 休眠与唤醒复活 / 清理孤点与零长边 / 长抽象节点。
"""

import os
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import maintenance                                   # noqa: E402
from relay_cognition import RelayCognition           # noqa: E402

PASS = 0
FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {msg}")
    else:
        FAIL += 1
        print(f"  [FAIL] {msg}")


def build_small(path, n_extra=10):
    """一张小图：2 个连着的吉他节点 + 1 个孤点 + 1 条零长边 + n_extra 个同词节点。"""
    g = RelayCognition(path, relay_gap="auto")
    a = g.add_node("吉他入门", tags=["吉他"], source="pretrained", )
    b = g.add_node("吉他进阶", tags=["吉他"], source="pretrained")
    g.add_edge(a, b, length=0.6)
    orphan = g.add_node("没人理的孤点", tags=["孤儿"], source="输入刺激")
    zero = g.add_node("零长边那头", tags=["零长"], source="pretrained")
    g.add_edge(a, zero, length=0.0)
    for i in range(n_extra):
        g.add_node(f"吉他练习{i}", tags=["吉他"], source="pretrained")
    for n in g.nodes.values():
        n["importance"] = 0.1                    # 都压到门槛附近，好观察衰减
    return g, orphan, zero


def main():
    tmp = tempfile.mkdtemp(prefix="maint_test_")
    try:
        path = os.path.join(tmp, "t.json")
        g, orphan_id, zero_id = build_small(path)
        g.save()

        print("\n【1】relay_gap 自适应")
        g2 = RelayCognition(path, relay_gap="auto", relay_gap_percentile=0.98)
        check(g2.relay_gap_info is not None, f"auto 模式算出 relay_gap={g2.relay_gap}")
        check(abs(g2.relay_retire - g2.relay_gap * 0.5) < 1e-9,
              f"relay_retire = relay_gap × 0.5（{g2.relay_retire}）")
        g3 = RelayCognition(path, relay_gap=2.5)
        check(g3.relay_gap == 2.5 and g3.relay_gap_info is None,
              "写死 2.5 时保持老行为（不标定）")

        print("\n【2】遗忘：dry-run 不写、apply 才写")
        rep = maintenance.maintain(path, apply=False, only="decay")
        check(rep["decay"]["decayed"] > 0, f"dry-run 报告了 {rep['decay']['decayed']} 个待衰减节点")
        g_check = RelayCognition(path)
        imp = g_check.nodes[orphan_id]["importance"]
        check(imp == 0.1, f"dry-run 后重要性未变（{imp}）")

        print("\n【3】衰减 + 休眠（多轮）")
        # 0.1 × 0.9^15 ≈ 0.021 < floor 0.1 → 应转休眠
        rep = maintenance.maintain(path, apply=True, only="decay", rounds=15)
        check(rep["decay"]["went_dormant"] > 0,
              f"标记休眠 {rep['decay']['went_dormant']} 个")
        check(bool(rep.get("backup")) and os.path.exists(rep["backup"]),
              f"apply 前自动备份：{os.path.basename(rep['backup'])}")
        g4 = RelayCognition(path)
        dormant = [n for n in g4.nodes.values() if n.get("status") == "dormant"]
        check(len(dormant) > 0, f"图里确实出现休眠节点（{len(dormant)} 个）")

        print("\n【4】休眠 ≠ 死：强刺激能唤醒并复活")
        target = dormant[0]
        imp_before = g4.nodes[target["id"]]["importance"]
        from semantic_eye import SemanticEye
        g4.eye = SemanticEye(mode="char")
        _, activated, _, pool = g4.feed(target["name"], learn=False, grow=False)
        revived = g4.nodes[target["id"]]["status"] == "active"
        check(revived, f"喂「{target['name'][:12]}」后被唤醒（status=active）")
        imp_after = g4.nodes[target["id"]]["importance"]
        check(imp_after > imp_before,
              f"唤醒同时重要性成长（{imp_before} → {imp_after}）")

        print("\n【5】清理：孤点 / 零长边")
        rep = maintenance.maintain(path, apply=True, only="prune")
        g5 = RelayCognition(path)
        check(all(n["id"] != orphan_id for n in g5.nodes.values()), "孤点被清掉")
        check(rep["prune"]["zero_len_clamped"] >= 1, "零长边被夹到下限")
        lengths = [e["length"] for e in g5.edges.values()]
        check(min(lengths) >= maintenance._cfg("MAINTAIN_MIN_EDGE_LENGTH", 0.15),
              f"图里最短边 ≥ 下限（{min(lengths)}）")

        print("\n【6】抽象：长出 cluster 节点")
        # 单独一张图：11 个节点共享"吉他"标签且都有边（不然会被上一步的孤点清理带走）
        cpath = os.path.join(tmp, "cluster.json")
        gc = RelayCognition(cpath, relay_gap="auto")
        hub = gc.add_node("吉他总览", tags=["吉他"], source="pretrained")
        for i in range(10):
            nid = gc.add_node(f"吉他练习{i}", tags=["吉他"], source="pretrained")
            gc.add_edge(hub, nid, length=0.6)
        gc.save()
        rep = maintenance.maintain(cpath, apply=True, only="clusters")
        g6 = RelayCognition(cpath)
        clusters = [n for n in g6.nodes.values() if n.get("type") == "cluster"]
        check(len(clusters) >= 1, f"新建抽象节点 {[c['name'] for c in clusters]}")
        if clusters:
            linked = [e for e in g6.edges.values() if e["source_id"] == clusters[0]["id"]]
            check(len(linked) >= 8, f"抽象节点连了 {len(linked)} 个成员（短边 0.55）")

        print("\n【7】不碰活图")
        live = os.path.join(HERE, "memory_graph.json")
        if os.path.exists(live):
            import hashlib
            h1 = hashlib.sha256(open(live, "rb").read()).hexdigest()
            maintenance.maintain(live, apply=False)
            h2 = hashlib.sha256(open(live, "rb").read()).hexdigest()
            check(h1 == h2, "对 memory_graph.json 跑 dry-run 后哈希不变")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 42)
    print(f"专项自检: {PASS} PASS / {FAIL} FAIL")
    print("=" * 42)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
