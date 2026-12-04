# -*- coding: utf-8 -*-
"""
交互式对话输入 (1.2)
======================
python chat.py            # 普通聊天：输入一句话，系统回忆记忆并回复
python chat.py --learn    # 学习模式：新对话会喂回演化引擎，真的被记住

输入格式：
  直接打一句话 -> 系统按整句检索记忆并回复
  带标签      -> 我想画画了 #画图,绘画   （标签用 # 开头，逗号分隔，更精准）
  退出        -> exit / quit / 退出
"""
import argparse
import json
import os

import config
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

LEARNED_FILE = "demo_learned.json"


def parse_input(line):
    """'文本 #标签1,标签2' -> (text, tags)"""
    text = line.strip()
    tags = []
    if "#" in text:
        text, _, tag_part = text.partition("#")
        text = text.strip()
        tags = [t.strip() for t in tag_part.replace("，", ",").split(",") if t.strip()]
    return text, tags


def load_learned():
    if os.path.exists(LEARNED_FILE):
        with open(LEARNED_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("turns", [])
    return []


def save_learned(turns):
    with open(LEARNED_FILE, "w", encoding="utf-8") as f:
        json.dump({"turns": turns}, f, ensure_ascii=False, indent=2)


def relearn(text, tags):
    """把新对话并入 STORY 重新演化 + 聚类，让记忆真正更新"""
    from lifecycle import LifecycleGraph, STORY
    from knowledge_graph import KnowledgeGraph
    from semantic_cluster import ClusterEngine

    turns = load_learned()
    turns.append({"text": text, "tags": tags})
    save_learned(turns)

    # 学习模式：新话题说2次就开坑记住（其余参数沿用默认）
    P = dict(LifecycleGraph().P)
    P.update(spawn_batch=2, orphan_cluster_min=2)
    g = LifecycleGraph(P=P)
    for t, tg in STORY:
        g.feed(t, tg)
    for item in turns:
        g.feed(item["text"], item["tags"])
    g.export("demo_lifecycle.json")

    kg = KnowledgeGraph("demo_lifecycle.json")
    ClusterEngine(kg, threshold=config.CLUSTER_THRESHOLD).run()
    kg.path = "demo_cluster.json"
    kg.save()
    return turns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--learn", action="store_true", help="把新对话喂回演化引擎，让它记住")
    args = ap.parse_args()

    from respond import DialogResponder
    rd = DialogResponder("demo_cluster.json")
    learned = load_learned()

    print("=" * 46)
    print("对话输入模式 (1.2)" + (" · 学习模式" if args.learn else ""))
    print("=" * 46)
    print("输入一句话回车，系统会回忆记忆并回复")
    print("带标签更精准：我想画画了 #画图,绘画")
    print("退出：exit / quit / 退出")
    print("-" * 46)
    if learned:
        print(f"(已学 {len(learned)} 条自定义对话)")

    while True:
        try:
            line = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line.lower() in ("exit", "quit", "退出"):
            break

        text, tags = parse_input(line)
        reply, ev = rd.respond(text, tags)
        print(f"系统> {reply}")
        if ev:
            evs = " / ".join(f"{e[2]['name'][:14]}({e[0]})" for e in ev[:2])
            print(f"      (记忆依据: {evs})")

        if args.learn and tags:
            learned = relearn(text, tags)
            rd = DialogResponder("demo_cluster.json")  # 刷新记忆
            print(f"      (已记住 #{len(learned)} 并重新聚类)")

    if args.learn and learned:
        print(f"\n学习完成，共记住 {len(learned)} 条新对话 -> demo_learned.json")
    print("再见~")


if __name__ == "__main__":
    main()
