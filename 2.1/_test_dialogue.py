# -*- coding: utf-8 -*-
"""对话状态的专项回归（_test_dialogue.py）—— 指代补得对，欠的问题不丢。

覆盖：
  1. 指代：有候选就补、没候选不动、你/我/他/她 一律不碰、只补第一处、长的优先
  2. Track.hear：提问会记成"欠着的"，陈述不会
  3. Track.replied：答上了销账、答不上继续欠着
  4. 欠着提问时，这一轮的意图源仍是那个提问（先答、再聊别的）
  5. focus 只留 3 个，last_topic 跟着走
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import dialogue                                      # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


print("=== 1. 指代 ===")
t, n = dialogue.resolve("它坏了", ["吉他"])
check("「它坏了」→「吉他 坏了」", t.startswith("吉他") and "坏了" in t, t)
check("说明里带着换了什么", n == ("它", "吉他"), str(n))

t, n = dialogue.resolve("它坏了", [])
check("没候选就不动", t == "它坏了" and n is None, f"{t} {n}")

t, n = dialogue.resolve("他刚才说的", ["吉他"])
check("「他」不碰（会搞错说话人）", t == "他刚才说的" and n is None, t)

t, n = dialogue.resolve("这个和那个都不对", ["深海回响", "吉他"])
check("只补第一处", t.count("深海回响") == 1 and "那个" in t, t)
check("补的是最靠前的候选", "深海回响" in t, t)

t, n = dialogue.resolve("刚才那个呢", ["吉他"])
check("「刚才那个」整体算一个代词", n == ("刚才那个", "吉他"), str(n))

t, n = dialogue.resolve("今天下雨", ["吉他"])
check("没有代词不动", t == "今天下雨" and n is None, t)

t, n = dialogue.resolve("它和它", ["吉他"])
check("第二处保持原样", t.count("它") == 1, t)

print("\n=== 2. hear：候选词来自上一句原话，提问会记成欠着的 ===")


def fake_tok(text):
    # 用她真用的分词器（生产就是 jieba），别拿假分词器测出假结论
    import jieba
    return jieba.lcut(text or "")


d = dialogue.Track(tokenize=fake_tok)
s1, src1, _n = d.hear("吉他弦断了")
check("陈述不欠账", d.pending is None)
check("候选词来自这句", "吉他弦断了" in d.candidates or "吉他" in d.candidates, str(d.candidates))
s2, src2, note = d.hear("它还能修吗")
check("指代补上了（它→吉他）", note is not None and note[1] in s2, f"{note} {s2}")
check("这一轮意图源是补过的句子", src2 == s2, src2)
check("提问记成欠着的", d.pending == s2, str(d.pending))
s3, src3, _ = d.hear("外面在下雨")
check("下一轮带着欠着的提问", src3 == s2, src3)
check("喂进图的还是这一句", s3 == "外面在下雨", s3)

print("\n=== 3. replied：答上销账、答不上继续欠 ===")
d2 = dialogue.Track(tokenize=fake_tok)
d2.hear("在吗")
check("此刻欠着一个", d2.pending is not None)
check("答不上 → 继续欠着", d2.replied("深海回响做完了") is False and d2.pending is not None)
check("答上了 → 销账", d2.replied("嗯，我在呢") is True and d2.pending is None)
check("没欠的时候销账是空操作", d2.replied("随便") is False)

print("\n=== 4. 陈述不会记成欠着的 ===")
d3 = dialogue.Track(tokenize=fake_tok)
d3.hear("我今天很累")
check("陈述不欠账", d3.pending is None)

print("\n=== 5. focus 只留 3 个 ===")
d4 = dialogue.Track()
d4.set_focus([("N1", "甲"), ("N2", "乙"), ("N3", "丙"), ("N4", "丁")])
check("focus 截到 3", len(d4.focus) == 3, str(d4.focus))
check("last_topic 是第一个", d4.last_topic == "甲", str(d4.last_topic))
check("focus_names 给名字", d4.focus_names() == ["甲", "乙", "丙"], str(d4.focus_names()))

print("\n" + "=" * 42)
print(f"对话状态自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
sys.exit(1 if FAIL else 0)
