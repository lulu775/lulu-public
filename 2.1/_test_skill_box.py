# -*- coding: utf-8 -*-
"""技能记忆盒子机制验证：封存 / 预览 / 嫁接 / 查重 / 隔离性"""
import sys, os, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
from relay_cognition import RelayCognition
from skill_box import export_skill_box, peek_skill_box, import_skill_box

TMP_SRC = "_tmp_box_src.json"
TMP_BOX = "_tmp_skill_box.json"
TMP_DST = "_tmp_box_dst.json"
TMP_DST2 = "_tmp_box_dst2.json"
for f in (TMP_SRC, TMP_BOX, TMP_DST, TMP_DST2):
    if os.path.exists(f):
        os.remove(f)

def find(g, name):
    for k, n in g.nodes.items():
        if n.get("name") == name:
            return k
    return None

# ---- 造一个烘焙技能图（含一条跨到别处的 relay，验证中继器不带走）----
g = RelayCognition(TMP_SRC)
bake = g.add_node("烘焙", tags=["烘焙", "技能"], source="对话", importance=0.7)
flour = g.add_node("面粉", tags=["烘焙"], source="对话", importance=0.5)
oven = g.add_node("烤箱", tags=["烘焙"], source="对话", importance=0.4)
recipe = g.add_node("食谱", tags=["烘焙"], source="对话", importance=0.3)
g.add_node("游戏", tags=["游戏"], source="对话")          # 无关节点，不应进盒
game = find(g, "游戏")
g.add_edge(bake, flour, length=0.8)
g.add_edge(bake, oven, length=1.0)
g.add_edge(bake, recipe, length=1.4)
g.add_edge(flour, recipe, length=1.2)
g.add_edge(bake, game, length=4.0)                        # 长边跨到游戏 → 会触发 relay
# 手动模拟一条跨接 relay：烘焙—游戏 差距过大
rid = g.add_relay(bake, game, value=0.3)
# 加点使用痕迹
g.nodes[bake]["usage_count"] = 42
g.nodes[bake]["last_active"] = "2026-08-18 20:00:00"
g.save()

print("源图节点:", len(g.nodes), "边:", len(g.edges))

# 1) 封存
rep = export_skill_box(g, ["烘焙"], TMP_BOX, title="烘焙技能", desc="面点烘焙的记忆", hops=2)
assert rep["nodes"] == 4, f"盒内节点数应=4(烘焙/面粉/烤箱/食谱)，实际{rep['nodes']}"
assert rep["edges"] >= 3, f"内部边应>=3，实际{rep['edges']}"
print("[PASS] 1 封存：节点4 边%d 不含游戏节点" % rep["edges"])

# 2) 盒内确实没有 relay、没有无关节点
with open(TMP_BOX, encoding="utf-8") as f:
    raw = json.load(f)
names = [n["name"] for n in raw["nodes"]]
assert not any("中继" in n for n in names), "中继器被带进盒子！"
assert "游戏" not in names, "无关节点混进盒子！"
assert raw["box"]["title"] == "烘焙技能"
print("[PASS] 2 盒子内容纯净：无 relay、无无关节点，元信息齐全")

# 3) 预览
pv = peek_skill_box(TMP_BOX)
assert pv["node_count"] == 4 and "烘焙" in pv["node_names"]
print("[PASS] 3 预览：%s | %s | %d 节点" % (pv["title"], pv["desc"], pv["node_count"]))

# 4) 嫁接进全新空图
g2 = RelayCognition(TMP_DST)
r2 = import_skill_box(g2, TMP_BOX)
assert r2["created"] == 4 and r2["merged"] == 0
assert g2.nodes[find(g2, "烘焙")]["usage_count"] == 42, "使用痕迹没保留！"
assert g2.nodes[find(g2, "烘焙")]["importance"] == 0.7, "重要性没保留！"
assert g2.get_edge(find(g2, "烘焙"), find(g2, "面粉")) is not None, "内部边没重建！"
assert r2["attached_clusters"] == 0  # 空图无 cluster，挂靠数应为 0
print("[PASS] 4 嫁接新图：4 节点全部重建，痕迹保留(usage=42, imp=0.7)，内部边重建")

# 5) 查重：导入到已有「烘焙」节点的图 → 合并不重复建
g3 = RelayCognition(TMP_DST2)
g3.add_node("烘焙", tags=["烘焙"], source="对话", importance=0.9)
g3.add_node("生活技能", tags=["生活技能"], ntype="cluster")
g3.add_node("烘焙簇", tags=["烘焙"], ntype="cluster")
g3.save()
r3 = import_skill_box(g3, TMP_BOX)
assert r3["created"] == 3, f"应只新建3个(面粉/烤箱/食谱)，实际{r3['created']}"
assert r3["merged"] == 1, "烘焙应被合并 tags"
assert "技能" in g3.nodes[find(g3, "烘焙")]["tags"], "tags 没合并！"
assert r3["attached_clusters"] == 3, f"面粉/烤箱/食谱应挂到烘焙簇，实际{r3['attached_clusters']}"
assert r3["edges_created"] >= 2
print("[PASS] 5 查重嫁接：烘焙合并tags，3 新节点挂到烘焙簇")

# 6) 隔离性：封存不改原图文件
mtime_src = os.path.getmtime(TMP_SRC)
g4 = RelayCognition(TMP_SRC)
rep4 = export_skill_box(g4, ["烘焙"], "_tmp_box2.json")
assert os.path.getmtime(TMP_SRC) == mtime_src, "封存改了原图文件！"
print("[PASS] 6 隔离性：封存/预览不碰原图")

# 7) 导入后目标图整体可用：feed 能点亮盒子里带进来的技能记忆
reply, act, _, _ = g2.feed("今天想做点烘焙", grow=False)
assert find(g2, "烘焙") in act, "嫁接后的技能记忆没被激活！"
print("[PASS] 7 接上就会：嫁接后 feed 直接点亮「烘焙」")

print("\nALL PASS OK")
for f in (TMP_SRC, TMP_BOX, TMP_DST, TMP_DST2, "_tmp_box2.json"):
    if os.path.exists(f):
        os.remove(f)
print("临时文件已清理")
