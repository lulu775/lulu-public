# -*- coding: utf-8 -*-
"""
intent.py —— 他说的是提问、命令，还是陈述？（纯规则，不用向量）

为什么要有这个（2026-10-18）：
    她"笨"的第一条不是知识少，是**不知道你在问还是在陈述**。
    实测：主人打「在吗」，她回「没有力气了就乖乖躺着，我帮你揉揉肚子」——
    这句话词面上跟"在吗"没关系，但她的嘴只按词重合度挑整句，没有"意图"这一维。

怎么判断（全是可以背下来的规则，没有模型）：
    1. 末尾 ？/吗/呢/么/嘛  → 提问
    2. 句中出现疑问词（怎么/为什么/什么/哪/多少/是不是/要不要…）→ 提问，并记住是**哪一类**问
    3. 句首是祈使词（帮我/把/别/启动/删/看一下…）或"动词 + 一下/吧" → 命令
    4. 其余 → 陈述

答句该长什么样（expected_ok）：
    这是一条**约束**，不是打分。嘴在检索时优先挑满足约束的句子：
      怎么样/如何 → 得带评价（好/还行/不错/挺/有点/一般…）
      为什么     → 得带原因（因为/所以/才/可能…）
      什么/啥    → 得带指认（是/叫/就是/有…）
      哪/哪儿    → 得带处所（在/去/里/这边…）
      多少/几    → 得带数量（数字/多/少/几…）
      吗/呢/是不是 → 得带是非答复（是/不是/对/要/不要/嗯…），且**短**（≤16 字，问句期望短答）
      命令       → 得是应答型（好/嗯/收到/我去/已经/马上…）
    挑不出来就退回原来的排序——宁可答得松，也不能把嘴堵死。
"""

import re

# ---------------- 词表（都可背下来，改这里就够） ----------------
_TAIL_Q = ("？", "?", "吗", "么", "嘛")   # 呢 见 _NI_TAIL：单独判，不然"我在呢"会被当成问句
_NI_TAIL = re.compile(r"^(你|您|他|她|它|我)(们)?呢[？?]?$")

_WH = [
    ("为什么", "why"), ("为啥", "why"), ("怎么会", "why"),
    ("怎么样", "how"), ("怎么着", "how"), ("怎么", "how"), ("如何", "how"),
    ("什么", "what"), ("啥", "what"),
    ("哪里", "where"), ("哪儿", "where"), ("哪个", "where"), ("在哪", "where"),
    ("多少", "howmany"), ("多久", "howmany"), ("多远", "howmany"),
    ("是不是", "yesno"), ("要不要", "yesno"), ("能不能", "yesno"),
    ("可不可以", "yesno"), ("有没有", "yesno"), ("好不好", "yesno"),
    ("对不对", "yesno"), ("行不行", "yesno"), ("会不会", "yesno"),
    ("吗", "yesno"),
]
# 顺序有讲究：先长后短，"为什么"不能被"什么"抢走

_CMD_HEAD = (
    "帮我", "给我", "替我", "跟我说", "告诉我", "麻烦", "请你", "请教我",
    "把", "别", "不要", "不用", "快去", "赶紧", "立刻", "马上",
    "删", "启动", "打开", "关掉", "关闭", "重启", "安装", "下载", "上传",
    "跑", "查", "改", "写", "发", "找", "整理", "检查", "确认", "备份",
    "看一下", "看看", "试试", "记得", "别忘了", "继续", "停",
)
_CMD_TAIL = ("一下", "一下吧", "下吧", "吧")

_ACK_HEAD = ("好", "嗯", "行", "收到", "我去", "我这就", "我已经", "已经",
             "马上", "没问题", "知道了", "明白", "当然", "可以", "当然可以",
             "ok", "OK", "好呀", "好嘞")

_SATISFY = {
    "how": ("好", "还行", "不错", "挺", "有点", "一般", "不太", "可以", "没问题",
            "就", "先", "然后", "用", "感觉", "还好", "凑合", "差不多"),
    "why": ("因为", "所以", "才", "可能", "大概", "怕", "由于", "要不然", "不然"),
    "what": ("是", "叫", "就是", "有", "没有", "东西", "那个", "这个"),
    "where": ("在", "去", "里", "边", "这儿", "那儿", "上面", "下面"),
    "howmany": ("一", "两", "二", "三", "四", "五", "六", "七", "八", "九", "十",
                "百", "千", "万", "多", "少", "几", "半"),
    "yesno": ("是", "不是", "对", "不对", "嗯", "没", "要", "不要", "好", "不好",
              "行", "不行", "能", "不能", "可以", "没有", "对呀", "是呀"),
}

_YESNO_MAX_LEN = 16
_YESNO_START = ("是", "对", "嗯", "没", "在", "好", "行", "要", "不", "能",
                "可以", "当然", "有", "别", "会", "在的", "嗯嗯")


# ---------------- 判别 ----------------
def classify(text):
    """'question' / 'command' / 'statement'"""
    t = (text or "").strip()
    if not t:
        return "statement"
    if t.endswith(_TAIL_Q) or _NI_TAIL.match(t) or question_type(t):
        return "question"
    if _is_command(t):
        return "command"
    return "statement"


def question_type(text):
    """'how'/'why'/'what'/'where'/'howmany'/'yesno'，不是提问返回 None"""
    t = (text or "").strip()
    if not t:
        return None
    for w, kind in _WH:                       # 长的在前，先命中先算
        if w in t:
            return kind
    return None


def _is_command(t):
    if any(t.startswith(h) for h in _CMD_HEAD):
        return True
    # "启动一下吧" / "删除了吗" 这种：命令词 + 句尾语气
    return len(t) <= 20 and any(h in t for h in ("帮我", "给我")) and t.endswith(_CMD_TAIL)


def is_question(text):
    t = (text or "").strip()
    return bool(t) and (t.endswith(_TAIL_Q) or bool(_NI_TAIL.match(t))
                        or question_type(t) is not None)


def is_ack(text):
    t = (text or "").strip().lstrip("“\"'「")
    return bool(t) and any(t.startswith(a) for a in _ACK_HEAD)


def expected_kind(stimulus):
    """这一句进来，她该回什么：'answer' / 'acknowledge' / None（随便说）"""
    kind = classify(stimulus)
    if kind == "question":
        return "answer"
    if kind == "command":
        return "acknowledge"
    return None


def expected_ok(stimulus, sentence):
    """句库里的这句，像不像对这一句的回答/应答？纯规则判断。"""
    s = (sentence or "").strip()
    kind = classify(stimulus)
    if kind == "statement":
        return True                             # 陈述不约束（空句也不挡）
    if not s:
        return False
    if kind == "command":
        return is_ack(s)
    if kind == "question":
        if is_question(s):
            return False                        # 不能拿问句回答问句
        qt = question_type(stimulus) or "yesno"
        if qt == "yesno":
            # 是非问：期望短答，而且一开口就是态度词（是/不是/嗯/没/在/好…）
            if len(s) > _YESNO_MAX_LEN:
                return False
            return s[:3].startswith(_YESNO_START)
        return any(w in s for w in _SATISFY.get(qt, ()))
    return True                                 # 陈述：不约束


def explain(stimulus):
    """给日志用的一句话：这句被当成什么、期望什么样的回答。"""
    kind = classify(stimulus)
    if kind == "question":
        qt = question_type(stimulus) or "yesno"
        return f"提问（{qt}）→ 期望带对应回答的句子"
    if kind == "command":
        return "命令 → 期望应答型（好/收到/我去/已经…）"
    return "陈述 → 不约束"


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tests = ["在吗", "你为什么老卡住", "这个怎么启动", "帮我把日志删掉", "别熬太晚",
             "我今天很累", "深海回响做完了", "你能带我去哪儿", "多少钱", "是不是坏了"]
    for t in tests:
        print(f"{t:<14} → {classify(t):<9} {question_type(t) or '':<8} {explain(t)}")
