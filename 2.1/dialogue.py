# -*- coding: utf-8 -*-
"""
dialogue.py —— 一段对话的状态：指代、欠着的问题、上一轮的焦点。（纯规则，不用向量）

为什么需要（2026-10-18）：
  1. **指代**：主人说「它坏了」，她只认得"坏"这个字——她不知道"它"指什么。
     不用向量也能补：**上一句主人说的短词就是候选表**，把代词换成候选里最强的那个。
     （第一版拿"上一轮激活的节点名"当候选，实测灾难：节点名常常是整段散文，
        「它」被换成 200 字的段落，句子直接崩。所以候选只从**原话的分词**里取。）
  2. **欠着的问题**：主人问「在吗」，她答了句无关的；下一轮主人换话题，那句话就永远没人答。
     `Track` 记住"还欠一个提问"，下一轮她的口水仍按那个提问挑（先答，再聊别的）。
  3. **焦点**：`set_focus` 只用来显示 "刚才说到哪"（`last_topic`），**不参与指代**。

用法（server / webui 各存一个 Track）：
    dlg = Track()
    dlg.tokenize = g.eye.tokenizer                  # 她的分词器（可选，缺了有正则兜底）
    fed, intent_src, note = dlg.hear(text)          # 补指代 + 决定按什么意图回
    g.feed(fed)                                      # 补过的句子喂进去（激活更准）
    ...
    dlg.replied(said)                                # 答上欠的账就销
    dlg.set_focus([(nid, name), ...])                # 只影响 last_topic

边界（宁可不动，也别乱补）：
  * 只补 它 / 这个 / 那个 / 刚才那个 这类**物**的指代；你/我/他/她 一律不碰
    （语料里「露露」是主人、"我"是她，代词一换就把说话人搞反）；
  * 只换**第一处**；
  * 候选为空就不换，句子原样返回。
"""

import re

import intent

# 长的在前：先匹配「刚才那个」，别被「那个」抢走
PRONOUNS = ("刚才说的那个", "刚才那个", "上面那个", "这个", "那个", "它")
_PRON_RE = re.compile("|".join(re.escape(p) for p in sorted(PRONOUNS, key=len, reverse=True)))
_PRON_SET = set(PRONOUNS)

# 候选里不要的词（代词本身、疑问词、口头语）
_STOP = {"什么", "怎么", "为什么", "这个", "那个", "现在", "时候", "一个", "我们",
         "你们", "他们", "还是", "就是", "觉得", "知道", "可以", "没有", "已经",
         "自己", "今天", "明天", "刚才", "一点", "有点", "真的", "好像", "应该"}


def find_pronoun(text):
    """返回 (start, end, word) 或 None"""
    m = _PRON_RE.search(text or "")
    return (m.start(), m.end(), m.group(0)) if m else None


def resolve(text, names):
    """把第一处代词换成 names 里最靠前的那个。

    返回 (新文本, (代词, 名字)) ；换不了就返回 (原文本, None)。
    """
    text = text or ""
    hit = find_pronoun(text)
    if not hit:
        return text, None
    for name in (names or []):
        if not name or name in _PRON_SET or len(name) > 6:
            continue
        start, end, word = hit
        return text[:start] + name + " " + text[end:], (word, name)
    return text, None


class Track:
    """一段对话的状态：候选词（指代用）、欠着的提问、焦点（只显示）。"""

    def __init__(self, tokenize=None):
        self.tokenize = tokenize
        self.candidates = []     # 上一句里出现的短词（指代候选）
        self.pending = None      # 欠着没答的提问（原话）
        self.focus = []          # [(nid, name)] 只用来显示 last_topic
        self.last_topic = None

    # ---------- 词 ----------
    def _words(self, text):
        """一句话 → 2~4 字的候选词（用她的分词器，没有就用正则兜底）"""
        t = text or ""
        if self.tokenize is not None:
            try:
                toks = list(self.tokenize(t))
            except Exception:                     # noqa: BLE001  分词器坏了也别炸
                toks = re.findall(r"[\u4e00-\u9fa5]{2,4}", t)
        else:
            toks = re.findall(r"[\u4e00-\u9fa5]{2,4}", t)
        out = []
        for w in toks:
            w = (w or "").strip()
            if 2 <= len(w) <= 4 and w not in _STOP and w not in _PRON_SET and w not in out:
                out.append(w)
        return out[:6]

    def focus_names(self):
        return [n for _i, n in self.focus if n]

    # ---------- 主人这一句进来 ----------
    def hear(self, text):
        """补指代 + 算出这一轮该按什么意图回。

        返回 (喂进图的句子, 决定意图的那句, 指代说明 or None)
        """
        base = text or ""
        resolved, note = resolve(base, self.candidates)
        src = self.pending or resolved
        if intent.classify(resolved) == "question":
            self.pending = resolved
        self.candidates = self._words(resolved)   # 这句的词 → 下一句的候选
        return resolved, src, note

    # ---------- 她说完之后 ----------
    def replied(self, said):
        """她答了：欠着的提问如果被满足了就销账。返回是否销账。"""
        if not self.pending:
            return False
        if intent.expected_ok(self.pending, said or ""):
            self.pending = None
            return True
        return False

    # ---------- 本轮焦点（只显示） ----------
    def set_focus(self, pairs):
        self.focus = list(pairs or [])[:3]
        if self.focus:
            self.last_topic = self.focus[0][1]
        return self.focus
