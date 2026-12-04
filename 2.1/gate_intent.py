# -*- coding: utf-8 -*-
"""
gate_intent.py —— 意图闸的量尺：同一批刺激，闸关 / 闸开，答句类型匹配率差多少。

为什么要有它：意图闸改的是"挑哪一句"，不是"她聪不聪明"。这种东西只靠感觉调必翻车，
所以要一个数：**被问的时候，她说出口的那句像不像回答**（规则判定，见 intent.expected_ok）。
陈述不约束，不参与统计。

用法：python gate_intent.py [--rounds 1]
"""

import argparse
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import config                                        # noqa: E402
import intent                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402

QUESTIONS = ["在吗", "你在干嘛呢", "今天开心吗", "为什么老是卡住",
             "直播做得怎么样了", "这个怎么启动", "你还记得深海那件事吗",
             "能帮我看看日志吗", "多少钱", "是不是又崩了"]
COMMANDS = ["帮我把日志删掉", "启动一下服务", "别熬太晚", "打开浏览器",
            "给我讲讲今天的事", "记得备份", "把那个进程关掉", "继续刚才的",
            "检查一下磁盘", "快点"]
STATEMENTS = ["我今天很累", "深海回响做完了", "吉他弦断了", "外面在下雨",
              "刚吃完饭", "代码跑通了", "有点困", "明天要早起",
              "钢琴课取消了", "我在想那个方案"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=1)
    args = ap.parse_args()

    g = run_v21.load_or_build_graph()
    mouth = getattr(talk, "_MOUTH", None)
    if mouth is None:
        print("没挂上嘴（config.TALK_MOUTH 不是 retrieval？）")
        return 1

    fixed_mood = {"arousal": 0.85, "fluency": 0.9, "curiosity": 5}
    orig_log = talk._log
    talk._log = lambda ev: None

    def one(stim):
        _, act, _, pool = g.feed(stim, learn=False, grow=False)
        items = run_v21.pick_talk_pool(
            run_v21.seed_first_order(pool, act), g.nodes, g, seed_ids=set(pool))
        mouth._history = []
        ev = talk.maybe_talk(fixed_mood, items, stimulus=stim, gap_words=[stim])
        return (ev or {}).get("said", "")

    try:
        rows = []
        for stim in QUESTIONS + COMMANDS + STATEMENTS:
            out = {}
            for gate in (False, True):
                config.TALK_MOUTH_INTENT_GATE = gate
                out[gate] = one(stim)
            rows.append((stim, out[False], out[True]))
    finally:
        talk._log = orig_log
        config.TALK_MOUTH_INTENT_GATE = True

    print("=" * 96)
    print(f"{'刺激':<16}{'闸关':<40}{'闸开':<40}")
    print("-" * 96)
    for stim, off, on in rows:
        print(f"{stim:<16}{off[:18]:<40}{on[:18]:<40}")

    def rate(kind_stims, gate):
        ok = tot = 0
        for stim, off, on in rows:
            if stim not in kind_stims:
                continue
            tot += 1
            if intent.expected_ok(stim, on if gate else off):
                ok += 1
        return ok, tot

    print("-" * 96)
    for label, group in (("提问", QUESTIONS), ("命令", COMMANDS)):
        o, t = rate(group, False)
        n, _t = rate(group, True)
        print(f"{label}：答句类型匹配  闸关 {o}/{t}  →  闸开 {n}/{t}")
    print("\n（陈述不约束，不统计；判据是 intent.expected_ok，规则写在 intent.py）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
