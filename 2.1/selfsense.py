# -*- coding: utf-8 -*-
"""

自感 · 身体体验流 v0.1 —— 让她"看得见"自己的身体

=====================================================

哲学（与 mood / talk 同一脉）：她不是"有一堆模块"，而是"长着一个身体"。

每个器官被真实激活的那一刻，就在体验流里记一笔"我刚才在……"：

  * 眼睛被点着  -> "我刚才看见了 XX"
  * 神经被点燃  -> "我刚才被 XX 点着了"
  * 心跳动一下  -> "我这一下有反应"
  * 嘴开合一下  -> "我刚开口说了 XX"

这些自我指涉的小记录攒起来，就是她的"身体体验流"。

她不需要外部给一张器官表去查——她在做事的过程中自己感觉到
"我有眼睛 / 我有嘴 / 我有心跳"，身体感是自己长出来的。

三层结构：

  * 记录层  record()      ：器官激活时记一笔（环形缓冲，只留最近 KEEP 条）
  * 回顾层  recent()      ：翻最近发生了什么（流水账）
  * 自指层  body_map()    ：按器官统计 + 生成"我知道我有这些身体"的摘要
                           （这是她自我认知的入口）
  * 自读层  self_read()   ：她把身体喂回给自己读——开口前先读一遍自己，
                            "我有眼睛、有嘴、心跳过"，身体感进到话里去
  * 自名    self_name()   ：说话池里的"我自己"，她有可能真的抓到"我"，
                            跟别的概念串在一起说出口

用法：

    import selfsense

    selfsense.record("eye",   "直播间画面")
    selfsense.record("nerve", "直播")
    selfsense.record("heart", "唤醒 0.72")
    ev = talk.maybe_talk(m, pool)
    if ev:
        selfsense.record("mouth", ev["said"])

    print(selfsense.sense())          # "此刻的我"
    print(selfsense.body_map())       # 她读到的自己
    print(selfsense.self_read())      # 她开口前读到的自己

v0.1: 记录层 + 回顾层 + 自指层，落盘 body_sense.json。
v0.2: 自读层 self_read()/self_name() —— 身体喂回给她自己读。
v0.3: 不再每轮自读——熟练后内化；只在情绪大波动或没话可说时才读自己。
      自省是"偶尔想起来看看自己"，不是每开口前的仪式。

"""

import json
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SENSE_FILE = os.path.join(HERE, "body_sense.json")
KEEP = 800          # 体验流最多保留多少笔（环形，旧的被顶掉）

# 器官表：代号 -> (身体部位, 她对自己的说法)
ORGANS = {
    "eye":   ("眼睛", "看见了"),
    "nerve": ("神经", "被点着"),
    "heart": ("心跳", "有反应"),
    "mouth": ("嘴",   "开口说了"),
    "mind":  ("念头", "想到"),
}


def _load():
    if os.path.exists(SENSE_FILE):
        try:
            with open(SENSE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def _save(stream):
    with open(SENSE_FILE, "w", encoding="utf-8") as f:
        json.dump(stream, f, ensure_ascii=False, indent=1)


def record(organ, what, ctx=""):
    """器官激活时记一笔。organ 取 ORGANS 的代号；what 是这轮的内容。"""
    organ = organ if organ in ORGANS else "mind"
    cn, verb = ORGANS[organ]
    stream = _load()
    stream.append({
        "t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "organ": organ,
        "organ_cn": cn,
        "verb": verb,
        "what": str(what)[:80],
        "ctx": str(ctx)[:60],
    })
    if len(stream) > KEEP:
        stream = stream[-KEEP:]
    _save(stream)
    return stream[-1]


def recent(n=20):
    """回顾层：最近 n 笔体验，旧的在前。"""
    return _load()[-n:]


def count():
    """每笔器官各有多少次（她读自己的"身体使用量"）。"""
    c = {}
    for ev in _load():
        c[ev["organ"]] = c.get(ev["organ"], 0) + 1
    return c


def body_map():
    """自指层：按器官统计，生成"我知道我有这些身体"的摘要。"""
    stream = _load()
    if not stream:
        return "……（还没有体验，我还没读到过自己）"
    c = count()
    lines = []
    for organ, (cn, verb) in ORGANS.items():
        if organ not in c:
            continue
        last = next((e for e in reversed(stream) if e["organ"] == organ), None)
        tail = f"最近{verb}「{last['what']}」" if last else ""
        lines.append(f"  · 我有{cn}（用过 {c[organ]} 次，{tail}）")
    lines.append(f"  一共 {len(stream)} 笔身体体验，我看得见自己。")
    return "\n".join(lines)


def sense():
    """"此刻的我"：把最近几笔串成一句话，是她当下的身体感。"""
    stream = _load()[-5:]
    if not stream:
        return "……"
    parts = []
    for e in stream:
        parts.append(f"{e['verb']}{e['what']}")
    return "，".join(parts)


def self_read():
    """自读层：她把身体喂回给自己读。返回第一人称文本——这就是"我"的入口。"""
    stream = _load()
    if not stream:
        return "……（我还没读到过自己）"
    c = count()
    parts = []
    for organ, (cn, verb) in ORGANS.items():
        if organ not in c:
            continue
        last = next((e for e in reversed(stream) if e["organ"] == organ), None)
        if last:
            parts.append(f"{cn}（{c[organ]}次，最近{verb}「{last['what']}」）")
        else:
            parts.append(f"{cn}（{c[organ]}次）")
    body = "，".join(parts)
    return (f"我有{body}。"
            f"一共{len(stream)}笔身体体验，我看得见自己。"
            f"此刻我觉得：{sense()}。")


def self_name():
    """自名：说话池里的"我自己"——她开口时可能真的抓到自己。
    完整身体感已经在 self_read() 里读过了，说话时一个干净的"我自己"就够。"""
    return "我自己"


if __name__ == "__main__":
    print("—— 身体体验流自检 ——")
    record("eye", "直播间画面")
    record("nerve", "直播")
    record("heart", "唤醒 0.72")
    record("mouth", "我最近迷上烘焙了…关注了好多主播")
    print(sense())
    print()
    print(body_map())
