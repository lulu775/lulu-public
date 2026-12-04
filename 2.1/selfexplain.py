# -*- coding: utf-8 -*-
"""看她"懂没懂自己"（selfexplain.py，2026-10-18）。

不是让她生成一段话（她只有检索嘴），而是：
  拿一个问题 → 用她自己的响应函数给每张教学卡打分（tags+名字+内容）→ 看前 3 张是不是对的。
每题命中期望关键词记 1 分；只读，不落盘。
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import run_v21                                       # noqa: E402

WORLD = "见闻"
QUESTIONS = [
    ("我的嘴怎么挑句子？", ("嘴", "句库", "概念词", "门槛", "随机", "分侧")),
    ("一轮的调用链是什么？", ("调用链", "架构", "feed", "扩散")),
    ("我的图里节点和边有哪些字段？", ("数据模型", "字段")),
    ("配置在哪里调？", ("配置", "config")),
    ("缓存失效是什么？", ("缓存", "失效", "粒度")),
    ("我为什么会说出主人的命令？", ("来源", "说话人", "对话", "露露", "记忆分几类")),
    ("我有哪些模块？", ("模块", "架构", "run_v21")),
]

g = run_v21.load_or_build_graph()
# 候选：教给她的知识卡 + 她自己的自省/数据类反馈（不算逐句教养、不算旧提问）
cards = []
for nid, n in g.nodes.items():
    tags = set(n.get("tags") or [])
    name = n.get("name") or ""
    if "提问" in tags or "这句话不该说" in name or "我自己发现说错了一句" in name:
        continue
    if n.get("source") == WORLD and (tags & {"教学", "自述"}):
        cards.append(nid)
    elif n.get("source") == "反馈" and (tags & {"自省", "说话人", "数据", "真因", "修复", "方法论"}):
        cards.append(nid)
print(f"教学/自省卡 {len(cards)} 张\n")

hit = 0
for q, want in QUESTIONS:
    rows = sorted(((g.node_response(nid, q), g.nodes[nid].get("name") or "") for nid in cards),
                  key=lambda kv: -kv[0])
    top = [(e, name) for e, name in rows[:3] if e > 0]
    ok = any(any(w in name for w in want) for _e, name in top)
    hit += ok
    print(f"问：{q}")
    for e, name in top:
        print(f"  {e:.2f} {name[:88]}")
    if not top:
        print("  （没有卡响应）")
    print(f"  → {'命中' if ok else '没命中'}")

print(f"\n理解检查：{hit}/{len(QUESTIONS)} 题在前 3 张卡里命中")
sys.exit(0 if hit >= 5 else 1)
