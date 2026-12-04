# -*- coding: utf-8 -*-
"""解耦回归：feed 生长 vs enrich 激活
验证 grow=False 只读、enrich 子词补点亮、回声过滤、无双写、旧调用兼容。
"""
import sys, os, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
from relay_cognition import RelayCognition

TMP = "_tmp_decouple_test.json"
if os.path.exists(TMP):
    os.remove(TMP)

def find(g, name):
    for k, n in g.nodes.items():
        if n.get("name") == name:
            return k
    return None

# ---- 预置真实记忆 ----
g = RelayCognition(TMP)
g.add_node("烘焙", tags=["烘焙"], source="对话")
g.add_node("直播", tags=["直播"], source="对话")
g.save()
print("初始节点:", len(g.nodes))

# 1) 整句首次提问 → enrich 子词补点亮烘焙
reply, act, log, pool = g.feed("我最近迷上烘焙了", grow=False)
act2 = g.enrich("我最近迷上烘焙了", act)
assert find(g, "烘焙") in act2, "烘焙没被 enrich 点亮！"
print("[PASS] 1 整句首次提问激活烘焙（enrich 子词补点亮）")

# 2) grow=False 不隐式生长
n_before = len(g.nodes)
g.feed("这是一句全新的没人响应的话题内容", grow=False)
assert len(g.nodes) == n_before, "grow=False 却长了节点！"
print("[PASS] 2 grow=False 只读，节点数不变 (%d)" % n_before)

# 3) 回声判定：短词放行、长句标记
g.add_node("你还记得我喜欢看直播吗", source="输入刺激")
g.save()
echo_nid = find(g, "你还记得我喜欢看直播吗")
assert not g.is_echo(find(g, "烘焙")), "短词烘焙被误判回声！"
assert g.is_echo(echo_nid), "长句回声没被标记！"
print("[PASS] 3 回声判定：短词放行 / 长句标记")

# 4) enrich 跳过回声节点
act3 = g.enrich("你还记得我喜欢看直播吗", {})
assert echo_nid not in act3, "回声节点被 enrich 点亮了！"
print("[PASS] 4 enrich 跳过回声节点")

# 5) grow=True 默认行为不变（旧调用方兼容）
g2 = RelayCognition(TMP)
n_before5 = len(g2.nodes)
g2.feed("全新话题甲")
assert len(g2.nodes) > n_before5, "grow=True 没生长！"
print("[PASS] 5 grow=True 默认行为兼容")

# 6) 无双写模拟：server 语义 = feed(只读) + enrich + add_memory(唯一写)
TMP2 = "_tmp_decouple_test2.json"
if os.path.exists(TMP2):
    os.remove(TMP2)
g3 = RelayCognition(TMP2)               # 全新空图
g3.feed("我最近迷上烘焙了", grow=False)  # 读
g3.enrich("我最近迷上烘焙了", {})         # 激活补强（不写）
g3.add_node("我最近迷上烘焙了", tags=["烘焙"], source="对话")  # 唯一写入
echo_nodes = [k for k, n in g3.nodes.items() if n.get("source") == "输入刺激"]
assert not echo_nodes, "feed 仍隐式生长了回声节点！"
same = [k for k, n in g3.nodes.items() if "烘焙" in n.get("name", "")]
assert len(same) == 1, "出现双写！同话题节点数=%d" % len(same)
print("[PASS] 6 无双写：仅 1 个节点，无 source=输入刺激 回声节点")

print("\nALL PASS OK")
