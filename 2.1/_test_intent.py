# -*- coding: utf-8 -*-
"""意图闸的专项回归（_test_intent.py）—— 规则对不对，不看她说得好不好听。

覆盖：
  1. 判类：提问 / 命令 / 陈述
  2. 疑问类型：怎么样(how) / 为什么(why) / 什么(what) / 哪儿(where) / 多少(howmany) / 吗(yesno)
  3. 答句约束：对的答句放行、错的挡住、拿问句答问句一律挡、是非问期望短答
  4. 命令 → 只认应答型
  5. 陈述 → 不约束（不能把嘴堵死）
  6. 空输入不炸
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import intent                                        # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


print("=== 1. 判类 ===")
for t, want in [("在吗", "question"), ("为什么老是卡住", "question"),
                ("这个怎么启动", "question"), ("帮我把日志删掉", "command"),
                ("别熬太晚", "command"), ("我今天很累", "statement"),
                ("深海回响做完了", "statement"), ("", "statement")]:
    check(f"「{t}」→ {want}", intent.classify(t) == want, intent.classify(t))

print("\n=== 2. 疑问类型 ===")
for t, want in [("直播做得怎么样", "how"), ("为什么", "why"), ("这是什么", "what"),
                ("你在哪儿", "where"), ("多少钱", "howmany"), ("你困吗", "yesno"),
                ("是不是坏了", "yesno")]:
    check(f"「{t}」→ {want}", intent.question_type(t) == want, intent.question_type(t))

print("\n=== 3. 答句约束（提问）===")
check("怎么样 → 「还行吧，凑合」放行", intent.expected_ok("今天怎么样", "还行吧，凑合"))
check("怎么样 → 「我今天很累」挡住", not intent.expected_ok("今天怎么样", "我今天很累"))
check("为什么 → 「因为卡住了」放行", intent.expected_ok("为什么卡住", "因为卡住了"))
check("为什么 → 「好呀」挡住", not intent.expected_ok("为什么卡住", "好呀"))
check("什么 → 「是深海回响」放行", intent.expected_ok("这是什么", "是深海回响"))
check("问句答问句一律挡（什么→「你也想知道吗」）",
      not intent.expected_ok("这是什么", "你也想知道吗"))
check("是非问 → 短答放行", intent.expected_ok("在吗", "嗯，我在呢"))
check("是非问 → 长句挡住",
      not intent.expected_ok("在吗", "嗯，我在这儿呢，不过刚才那个脚本还在跑着，你要不要等一会儿再说"))
check("是非问 → 没有是非词挡住", not intent.expected_ok("在吗", "深海回响那部分我还没动"))

print("\n=== 4. 命令 → 应答型 ===")
check("命令 → 「好，我去删」放行", intent.expected_ok("帮我把日志删掉", "好，我去删"))
check("命令 → 「已经删干净了」放行", intent.expected_ok("帮我把日志删掉", "已经删干净了"))
check("命令 → 「深海回响做完了」挡住", not intent.expected_ok("帮我把日志删掉", "深海回响做完了"))

print("\n=== 5. 陈述 → 不约束 ===")
check("陈述不约束（随便哪句都算）", intent.expected_ok("我今天很累", "深海回响做完了"))
check("陈述不约束（空句也不挡）", intent.expected_ok("深海回响做完了", ""))

print("\n=== 6. 观察窗的台词 ===")
check("explain 给提问说明", "提问" in intent.explain("在吗"), intent.explain("在吗"))
check("explain 给命令说明", "命令" in intent.explain("帮我删掉"), intent.explain("帮我删掉"))
check("explain 给陈述说明", "陈述" in intent.explain("我累了"), intent.explain("我累了"))
check("expected_kind：提问→answer", intent.expected_kind("在吗") == "answer")
check("expected_kind：命令→acknowledge", intent.expected_kind("帮我删掉") == "acknowledge")
check("expected_kind：陈述→None", intent.expected_kind("我累了") is None)

print("\n" + "=" * 42)
print(f"意图闸自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
sys.exit(1 if FAIL else 0)
