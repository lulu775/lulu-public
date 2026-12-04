# -*- coding: utf-8 -*-
"""探针：从 memory_graph.json 抓最兴奋的节点，让她开口。"""
import sys, json, os, random
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = r"D:\AI大模型\自适应\2.1"
sys.path.insert(0, BASE)
import config
import talk

with open(os.path.join(BASE, "memory_graph.json"), encoding="utf-8") as f:
    g = json.load(f)

nodes = g["nodes"]

# 最"醒"的贴：excitation 最高，其次 usage_count 高（被翻得多）
active = sorted(nodes, key=lambda n: (n.get("excitation", 0), n.get("usage_count", 0)), reverse=True)
top = active[:8]
print("=== 当前最兴奋的 8 张贴 ===")
for n in top:
    print(f"  [{n['excitation']:.2f} / 用过{n.get('usage_count',0)}次] {n['name']}")

# 构造 (id, name) 池，模拟"兴奋顺着线传开"后的取材池
pool = [(n["id"], n["name"]) for n in top]
random.seed(7)

# 用兴奋 mood 触发一次开口（不写日志的学习钩子，避免污染）
mood = {"arousal": 0.85, "fluency": 0.90, "curiosity": 5}
ev = talk.maybe_talk(mood, pool)
if ev:
    print(f"\n她开口了：「{ev['said']}」")
    print("用到的贴:", [g["id"] for g in []])
else:
    print("\n没触发（阈值内平静）")

# 再试一次：直接 blabber 看随机串
print("\n=== 再串三次（随机种子） ===")
for s in range(3):
    random.seed(10 + s)
    said, used = talk.blabber(pool)
    print(f"  「{said}」 <- {used}")
