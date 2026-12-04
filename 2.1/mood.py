# -*- coding: utf-8 -*-
"""
情绪引擎 v2.1 —— 长在图自己身上的情绪反馈回路
================================================
哲学（与 2.0 一致）：没有中央情绪中心，情绪不是贴在节点上的标签。

  * 读数层：情绪 = 网络整体状态的统计读数（旁观者视角，不写入任何节点）
      - 唤醒度 arousal   = 点火扩散后激活节点覆盖比例（网络有多"精神"）
      - 顺畅度 fluency   = 扩散中信号成功传导的比例（路通不通 -> 烦不烦）
      - 好奇心 curiosity = 扩散碰到的"新面孔"数量（最近出生/几乎没被用过的节点）
  * 调制层：读数反过来影响扩散参数，情绪改变行为
      - 唤醒度高 -> 建议调低阈值/多扩散，网络更兴奋、更愿意外扩
      - 顺畅度低 -> 输出堵点，建议触发中继/重连（烦了 -> 去开路）
      - 好奇心高 -> 生成 curious_list.txt（好奇清单），供主动搜索使用

用法：
  python mood.py                       # 跑一轮情绪读数（默认 demo_cluster.json）
  python mood.py --graph demo_lifecycle.json
  python mood.py --seeds 5 --rounds 4
"""
import argparse
import json
import os
import sys
from collections import deque
from datetime import datetime

import config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

CURIOUS_FILE = config.CURIOUS_FILE
MOOD_LOG = config.MOOD_LOG
NEW_FACE_TOP = config.NEW_FACE_TOP   # created_at 最新的多少节点算"新面孔"


def load_graph(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    nodes = {n["id"]: n for n in data["nodes"]}
    adj = {}
    for e in data["edges"]:
        adj.setdefault(e["source_id"], []).append((e["target_id"], e["strength"]))
        adj.setdefault(e["target_id"], []).append((e["source_id"], e["strength"]))
    return nodes, adj


def pick_seeds(nodes, k):
    """种子 = 最近创建的节点（网络此刻"刚在想"的东西）"""
    ranked = sorted(nodes.values(), key=lambda n: n.get("created_at", ""), reverse=True)
    return [n["id"] for n in ranked[:k]]


def spread(nodes, adj, seeds, threshold, rounds):
    """本地点火扩散：能量 = e * strength，低于 threshold 传不动（记为一次截断）"""
    energy = {s: 1.0 for s in seeds}
    fired = set()
    queue = deque((s, 1.0) for s in seeds)
    carried = blocked = 0          # 成功传导 / 被截断
    touched = set(seeds)           # 被激活波及到的节点
    for _ in range(rounds):
        nxt = []
        while queue:
            nid, e = queue.popleft()
            if nid in fired:
                continue
            fired.add(nid)
            for nb, strength in adj.get(nid, []):
                send = e * strength
                if send < threshold:
                    blocked += 1
                    continue
                carried += 1
                energy[nb] = energy.get(nb, 0.0) + send
                touched.add(nb)
                nxt.append((nb, energy[nb]))
        queue = deque(nxt)
        if not queue:
            break
    activated = {k: v for k, v in energy.items() if v >= threshold}
    return activated, carried, blocked, touched


def read_mood(nodes, adj, seeds, threshold, rounds):
    activated, carried, blocked, touched = spread(nodes, adj, seeds, threshold, rounds)
    arousal = len(activated) / max(1, len(nodes))
    fluency = carried / max(1, carried + blocked)

    # 好奇心：扩散碰到的节点里，有多少是"新面孔"（created_at 最新的一批）
    newest_ids = {n["id"] for n in sorted(nodes.values(),
                  key=lambda n: n.get("created_at", ""), reverse=True)[:NEW_FACE_TOP]}
    # 加上几乎没用过的（usage_count 最低的一批）
    unused_ids = {n["id"] for n in sorted(nodes.values(),
                 key=lambda n: n.get("usage_count", 0))[:NEW_FACE_TOP]}
    fresh = touched & (newest_ids | unused_ids)
    curiosity = len(fresh)

    return {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "arousal": round(arousal, 3),
        "fluency": round(fluency, 3),
        "curiosity": curiosity,
        "activated": len(activated),
        "total": len(nodes),
        "carried": carried,
        "blocked": blocked,
        "seeds": seeds,
        "fresh_nodes": sorted(fresh),
    }


def modulate(mood):
    """把读数变成行动建议（调制层）。不建中央，只输出参数倾向供扩散/搜索环节使用。"""
    tips = []
    if mood["arousal"] > 0.6:
        tips.append(f"唤醒度高({mood['arousal']})：网络活跃，建议 threshold 调低 0.05、扩散更放开（更兴奋）")
    elif mood["arousal"] < 0.2:
        tips.append(f"唤醒度低({mood['arousal']})：网络在休息，建议只做轻量维护，别强行点火")

    if mood["fluency"] < 0.5:
        tips.append(f"顺畅度低({mood['fluency']})：信号到处被截断，建议对弱边触发中继器/重连（烦了就去开路）")
    else:
        tips.append(f"顺畅度({mood['fluency']})：传导畅通，维持现状")

    if mood["curiosity"] >= 3:
        tips.append(f"好奇心({mood['curiosity']})：出现新面孔，生成好奇清单 -> {CURIOUS_FILE}")
    return tips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", default="demo_cluster.json")
    ap.add_argument("--seeds", type=int, default=5, help="点火种子节点数")
    ap.add_argument("--rounds", type=int, default=6, help="扩散轮数上限")
    ap.add_argument("--threshold", type=float, default=0.25, help="激活阈值")
    args = ap.parse_args()

    nodes, adj = load_graph(args.graph)
    seeds = pick_seeds(nodes, args.seeds)
    mood = read_mood(nodes, adj, seeds, args.threshold, args.rounds)
    tips = modulate(mood)

    # 好奇清单落盘（给 fetch_by_search 等主动搜索环节用）
    if mood["curiosity"] >= 3:
        with open(CURIOUS_FILE, "w", encoding="utf-8") as f:
            for nid in mood["fresh_nodes"]:
                f.write((nodes[nid].get("name") or nodes[nid].get("title") or nid) + "\n")

    # 情绪日志（按轮追加，可画情绪曲线）
    with open(MOOD_LOG, "a", encoding="utf-8") as f:
        f.write(f"[{mood['time']}] arousal={mood['arousal']} fluency={mood['fluency']} "
                f"curiosity={mood['curiosity']} activated={mood['activated']}/{mood['total']} "
                f"seeds={','.join(mood['seeds'][:3])}\n")

    # 报告
    print("=" * 46)
    print("情绪读数 v2.1")
    print("=" * 46)
    print(f"时间     : {mood['time']}")
    print(f"唤醒度   : {mood['arousal']:.3f}  ({mood['activated']}/{mood['total']} 节点被激活)")
    print(f"顺畅度   : {mood['fluency']:.3f}  (传导 {mood['carried']} 次 / 截断 {mood['blocked']} 次)")
    print(f"好奇心   : {mood['curiosity']}  (扩散碰到的 {mood['fresh_nodes'][:8]}")
    print(f"种子     : {mood['seeds'][:5]}")
    print("\n-- 调制建议 --")
    for t in tips:
        print(" ·", t)
    if mood["curiosity"] >= 3:
        print(f"\n好奇清单已写入 {CURIOUS_FILE}")
    print(f"情绪日志已追加到 {MOOD_LOG}")


if __name__ == "__main__":
    main()
