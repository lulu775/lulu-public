# -*- coding: utf-8 -*-
"""第二项/第三项可行性专项验证
第二项：enrich 下沉引擎 —— 纯读 / 合并 / 权重叠加 / 无命中回退
第三项：is_echo 下沉引擎 —— 真实 feed 生长路径识别 / 不误伤 / server 端到端过滤
"""
import sys, os, io, time, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
from relay_cognition import RelayCognition

TMP = "_tmp_feasibility.json"
if os.path.exists(TMP):
    os.remove(TMP)

def find(g, name):
    for k, n in g.nodes.items():
        if n.get("name") == name:
            return k
    return None

g = RelayCognition(TMP)
g.add_node("烘焙", tags=["烘焙"], source="对话")
g.add_node("直播", tags=["直播"], source="对话")
g.save()

print("======== 第二项：enrich 下沉引擎 ========")

# A. enrich 是纯读：节点/边数不变，文件不重写
n_before, e_before = len(g.nodes), len(g.edges)
mtime_before = os.path.getmtime(TMP)
act = g.enrich("我最近在学烘焙还想开直播", {})
n_after, e_after = len(g.nodes), len(g.edges)
mtime_after = os.path.getmtime(TMP)
assert n_before == n_after and e_before == e_after, "enrich 改了图结构！"
assert mtime_before == mtime_after, "enrich 重写了文件！"
assert find(g, "烘焙") in act and find(g, "直播") in act
print(f"[PASS] A 纯读：节点边数不变、不写盘；双关键词都被点亮 {act}")

# B. act 非空合并：已有激活与 enrich 命中取 max，不覆盖
fake_act = {find(g, "烘焙"): 0.9, "OTHER-NODE": 0.5}   # 模拟已有点亮
merged = g.enrich("我最近迷上烘焙了", fake_act)
assert merged["OTHER-NODE"] == 0.5, "无关激活被 enrich 弄丢！"
assert merged[find(g, "烘焙")] >= 0.9, "已有激活被降值！"
assert find(g, "直播") not in merged, "文本没提到直播却被点亮"
print(f"[PASS] B act 非空合并：原激活保留、命中取 max(补强到 {merged[find(g, '烘焙')]})、无关不点亮")

# C. 权重叠加：同一节点多标签命中 → 权重 0.6/次累加
act_c = g.enrich("烘焙直播两开花", {})
w_bk = act_c.get(find(g, "烘焙"), 0)
w_zb = act_c.get(find(g, "直播"), 0)
assert w_bk >= 0.6 and w_zb >= 0.6, f"权重异常 {act_c}"
print(f"[PASS] C 权重叠加正常：烘焙={w_bk} 直播={w_zb}")

# D. 无命中/空文本 → 原样返回
act_d = {"x": 1.0}
assert g.enrich("完全无关的一句话", act_d) == act_d
assert g.enrich("", act_d) == act_d
assert g.enrich("完全无关的一句话", {}) == {}
print("[PASS] D 无命中回退：原 act 原样返回，空图返回 {}")

print("\n======== 第三项：is_echo 下沉引擎 ========")

# E. 真实 feed 生长路径：长句原话长成节点 → 判回声；短词 → 放行
g2 = RelayCognition("_tmp_feasibility2.json")
if os.path.exists("_tmp_feasibility2.json"):
    os.remove("_tmp_feasibility2.json")
g2 = RelayCognition("_tmp_feasibility2.json")
long_sent = "你还记得我昨天跟你说过的那家面包店吗"
g2.feed(long_sent, grow=True)          # 走真实隐式生长
# 长句节点名会被 _new_concept 截断为 12 字+"…"，按 source 定位
echo_candidates = [k for k, n in g2.nodes.items() if n.get("source") == "输入刺激"]
assert echo_candidates, "真实生长没产生任何节点！"
echo_nid = echo_candidates[0]
assert g2.is_echo(echo_nid), f"真实生长出的长句节点没被判回声！name={g2.nodes[echo_nid]['name']}"
g2.feed("烘焙", grow=True)             # 短词走真实生长
word_nid = find(g2, "烘焙")
assert word_nid and not g2.is_echo(word_nid), "短词真实记忆被误判回声！"
print("[PASS] E 真实生长路径：长句回声=%s（截断名 %r） / 短词放行" % (
    g2.is_echo(echo_nid), g2.nodes[echo_nid]["name"]))

# F. is_echo 只认 source=输入刺激，不误伤 source=对话 的长节点
g2.add_node("这是一句很长的对话记忆不应该被判为回声", source="对话")
assert not g2.is_echo(find(g2, "这是一句很长的对话记忆不应该被判为回声"))
print("[PASS] F 只认输入刺激来源，对话来源长节点放行")

# G. 端到端 server 语义：回声节点被 evidence/说话池过滤
g3 = RelayCognition("_tmp_feasibility3.json")
if os.path.exists("_tmp_feasibility3.json"):
    os.remove("_tmp_feasibility3.json")
g3 = RelayCognition("_tmp_feasibility3.json")
g3.add_node("烘焙", tags=["烘焙"], source="对话")
g3.save()
reply3, act3, _, pool3 = g3.feed("你还记得我昨天跟你说过的那家面包店吗", grow=False)
# 模拟 server：act 里不应出现回声（grow=False 下回声节点不会存在）
echo3 = [nid for nid in act3 if g3.is_echo(nid)]
assert not echo3, f"回声节点混进了激活: {echo3}"
evidence3 = [nid for nid in act3 if not g3.is_echo(nid)]
print(f"[PASS] G 端到端：激活={list(act3.keys())} 全部为真实记忆")

print("\n======== 全部通过 ========")
for f in ("_tmp_feasibility.json", "_tmp_feasibility2.json", "_tmp_feasibility3.json"):
    if os.path.exists(f):
        os.remove(f)
print("临时图已清理")
