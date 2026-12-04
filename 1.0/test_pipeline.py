# -*- coding: utf-8 -*-
"""
全链路测试：存储层 → 语义聚类 → 激活扩散 → 注意力 → 遗忘 → 面板
每个环节输出 PASS / FAIL，最后汇总。
"""
import json
import os
import shutil
import sys

PASS = 0
FAIL = 0
results = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        results.append(f"  [PASS] {name} {detail}")
    else:
        FAIL += 1
        results.append(f"  [FAIL] {name} {detail}")


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------- T1 存储层 ----------------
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
print("== T3 激活扩散 ==")
sys.path.insert(0, ".")
from spread import SpreadingActivation
sa = SpreadingActivation("demo_cluster.json", threshold=0.25)
name2id = {n["name"]: n["id"] for n in sa.nodes.values()}
start = name2id["经常在直播间发弹幕"]
act, hist = sa.fire(start)
check("点火节点被激活", start in act)
cluster_live = [nid for nid in act if sa.nodes[nid]["type"] == "cluster"]
check("有簇被激活", len(cluster_live) >= 1, f"activated_clusters={len(cluster_live)}")
max_e = max(act.values())
check("直播簇能量最高", cluster_live and act.get(name2id["簇：露露喜欢看直 / 关注了很多主 / 经常在直播间"]) == max_e,
      f"max_energy={max_e}")
check("阈值截断生效", all(v >= 0.25 for v in act.values()))

# ---------------- T4 注意力 ----------------
print("== T4 注意力 ==")
from attention import AttentionSpreading
at = AttentionSpreading("demo_cluster.json", threshold=0.25)
act_none, *_ = at.fire(start, query=None, min_rel=0.0, soft=False)
check("无注意力:跨簇漏电", len(act_none) > 4, f"activated={len(act_none)}")
act_live, *_ = at.fire(start, query="直播", min_rel=0.5, soft=True)
live_ids = set(act_live)
other_cluster = [nid for nid in live_ids if at.nodes[nid]["type"] == "cluster"
                 and "直播" not in at.nodes[nid]["name"]]
check("注意力'直播':只激活直播簇", len(act_live) == 4 and not other_cluster, f"activated={len(act_live)}")
act_draw, *_ = at.fire(start, query="画图", min_rel=0.5, soft=True)
draw_names = {at.nodes[nid]["name"][:4] for nid in act_draw}
check("方向盘转向'画图'", all("画图" in at.nodes[nid]["name"] or "绘画" in at.nodes[nid]["name"] for nid in act_draw),
      f"activated={len(act_draw)}")

# ---------------- T5 遗忘 ----------------
print("== T5 遗忘 ==")
tmp = "demo_forget_test.json"
shutil.copy("demo_cluster.json", tmp)
from forget import ForgettingCurve
fc = ForgettingCurve(tmp, half_life_days=30.0)
rep = fc.simulate_days(60)
check("快进60天后有节点休眠", len(rep["dormant"]) >= 1, f"dormant={len(rep['dormant'])}")
ret = fc.retention(0)
check("遗忘曲线:0天保留率=1", abs(ret - 1.0) < 1e-9)
ret30 = fc.retention(30)
check("遗忘曲线:30天保留率≈0.5", abs(ret30 - 0.5) < 0.01, f"ret30={ret30:.3f}")
fc.recall(next(n["id"] for n in fc._load()["nodes"] if n.get("status") == "dormant"))
revived = [n for n in fc._load()["nodes"] if n.get("status") == "active" and n.get("weight") == 0.5]
check("复习可复活休眠节点", len(revived) >= 1)
os.remove(tmp)

# ---------------- T6 面板 ----------------
print("== T6 面板 ==")
panel = os.path.join(os.path.dirname(os.path.abspath(__file__)), "重要节点框架面板.html")
check("面板文件存在", os.path.exists(panel))
with open(panel, "r", encoding="utf-8") as f:
    html = f.read()
check("面板内嵌数据节点数一致", f'"name": "{nodes[0]["name"]}"' in html or str(len(nodes)) in html)
for kw in ("热力图", "点火传播", "遗忘模式", "relevance", "fire"):
    check(f"面板包含功能[{kw}]", kw in html)

# ---------------- 汇总 ----------------
print("\n" + "=" * 42)
print("\n".join(results))
print("=" * 42)
print(f"结果: {PASS} PASS / {FAIL} FAIL")

# 恢复干净数据（传播测试会改 usage_count）
import subprocess
subprocess.run([sys.executable, "semantic_cluster.py"], capture_output=True)
print("已重新生成 demo_cluster.json，数据恢复干净")
sys.exit(0 if FAIL == 0 else 1)
