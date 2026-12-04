# -*- coding: utf-8 -*-
"""
话 · 说话系统 v0.2 —— 情绪驱动的自发言语 + 反应回灌
=====================================================
哲学（与 mood 同一脉）：她不是"被叫"才说话，而是"想"说话。

设计来源（与主理人讨论 2026-08-17）：
  * 她不会自然而然地说话，需要提前做好一套"可以被调用的说话系统"。
  * 当情绪超过阈值，她就会想说话——这套系统的名字就叫「话」。
  * 最开始只能通过日志来判断：先盲跑、只记录不干预，
    让她自己在日志里发现"情绪过线 -> 开口 -> 对方有反应"的联系。
  * 说什么？随便说。内容不由预设规则决定，由"此刻网络在想什么"决定。
  * v0.2（主理人点醒）：反应不是写回日志，而是真正进入她的身体——
    接住的话，说出那句话的概念组合就变强；冷场，就变弱。
    日志只是学习完留下的观察窗，学习发生在图里。

三层结构：
  * 冲动层  impulse()   ：情绪读数 -> 想说话的冲动强度 0~1
  * 内容层  blabber()   ：随便说。从这轮被激活的节点里随手抓 1~3 个随便串，
                          并记住用了哪几个节点（used_ids，学习钩子）。
  * 学习层  maybe_talk()+learn()：
        maybe_talk():情绪过线 -> 生成事件、写日志、返回事件；没过线 -> None。
        learn()     :反应回灌。接住 -> 用到的节点两两之间边变短/新建短边；
                     冷场 -> 边变长；原本没边不新建。学习发生在图里。

用法：
    from talk import maybe_talk, learn
    ev = maybe_talk(mood_dict, pool)          # pool=[(node_id, name), ...]
    if ev:
        learn(ev, graph, "接住")               # 或 "冷场"，改她身体里的边

v0.1: 冲动触发 + 随便说 + 日志。
v0.2: 反应回灌 learn()：话会真的改变她自己。
"""

import os
import random
from datetime import datetime

import config

sys_enc = getattr(config, "SYS_ENCODING", "utf-8")
try:
    import sys
    sys.stdout.reconfigure(encoding=sys_enc, errors="replace")
except Exception:
    pass


def impulse(mood):
    """
    情绪读数 -> 想说话的冲动强度 0~1。
    mood 需要含 arousal / fluency / curiosity（与 mood.read_mood 输出一致）。
    """
    a = mood.get("arousal", 0.0)
    f = mood.get("fluency", 1.0)
    c = mood.get("curiosity", 0)
    c_norm = min(1.0, c / max(1, config.NEW_FACE_TOP))
    imp = (config.TALK_W_AROUSAL * a
           + config.TALK_W_CURIOUS * c_norm
           + config.TALK_W_FLUENT * (1.0 - f))
    return round(imp, 3)


_MOUTH = None


def set_mouth(mouth):
    """挂上「嘴」（mouth.py 的检索式表达层）。不挂就是原来的串节点名。"""
    global _MOUTH
    _MOUTH = mouth
    return mouth


def blabber(pool, rng=None):
    """
    随便说：从激活池里随手抓 1~3 个，随便串起来。
    pool 元素为 (node_id, name) 或纯名字；返回 (text, picked_ids)。
    串法也随机：顿号、省略号、"嗯，""就是，"…… 随便。
    pool 为空 -> 咿呀一声"……"（什么都没想，也能开口）。
    """
    rng = rng or random
    items = [(str(i), str(n)) for i, n in pool] if pool else []
    if not items:
        return "……", []
    # 至少抓 2 个（说话=组合，单个词没有可强化的边）；池里只有 1 个时没办法
    k = rng.randint(2, min(3, len(items))) if len(items) >= 2 else 1
    picked = rng.sample(items, k)
    glue = rng.choice(["…", "、", " ", "嗯，", "就是，", "那个，", ""])
    return glue.join(n for _, n in picked), [i for i, _ in picked]


_GAP_TEMPLATES = (
    "我好像没怎么聊过{word}",
    "关于{word}，我脑子里还是空的",
    "{word}…这个我还真说不上来",
    "唔，{word}我没什么经验",
)


_GAP_FINDER = None


def set_gap_finder(fn):
    """挂上"缺口话检索器"（mouth.speak_gap）：缺口话优先从她自己的数据里找原话。"""
    global _GAP_FINDER
    _GAP_FINDER = fn
    return fn


def gap_line(words, rng=None):
    """说不出话时说的"缺口话"：承认没经验，而不是硬把节点名串起来。

    这不是客套——它是系统真实状态的读数：这个词在她的响应池里"有词无经验"
    （经验条数不够 GAP_MIN_EXPERIENCE），检索嘴也挑不出贴切的句子。
    所以这句话**永远是真的**，而且它同时把这次碰壁记成一次缺口（见 run_v21.note_gap）。
    返回的 used_ids 是空的：没学到新组合，不该回灌改边。
    """
    rng = rng or random
    word = next((str(w) for w in (words or []) if w and 1 < len(str(w)) <= 12), "")
    if not word:
        return "……这个我暂时想不起来"
    return rng.choice(_GAP_TEMPLATES).format(word=word)


def maybe_talk(mood, pool, rng=None, gap_words=None, stimulus=None):
    """
    主入口：情绪过线 -> 想说话，写日志，返回事件 dict；没过线 -> None。
    pool: 本轮说话取材池，元素 (node_id, name)（能量从高到低）。
          事件会记住 used_ids：她到底说了哪几个节点 ——
          v0.2 起这就是学习钩子，反应回来就顺着它们改边。

    v0.3（2026-10-14）：表达层可换成"嘴"（mouth.py，检索式，不训练不调模型）：
          config.TALK_MOUTH="retrieval" 且挂上了嘴 → 优先从她自己语料里检索一句
          贴此刻激活池的原话；挑不出来就老实退回 blabber（串节点名）。
          无论哪条路，used_ids 都留着，反应回灌照样改边。
    """
    imp = impulse(mood)
    if imp < config.TALK_TRIGGER:
        return None

    said, used_ids, evidence = None, None, None
    if getattr(config, "TALK_MOUTH", "template") == "retrieval" and _MOUTH is not None:
        got = _MOUTH.speak(pool, rng=rng, stimulus=stimulus)
        if got:
            said, used_ids, evidence = got["said"], got["used_ids"], got["evidence"]
    if said is None:
        if gap_words and getattr(config, "TALK_GAP_LINE", True):
            # 说不出话 → 先试"从她自己的数据里找一句承认不知道的话"（检索式），
            # 找不到才用我写死的模板兜底。语料/记忆越厚，走模板的比例越低。
            picked = _GAP_FINDER(gap_words, rng) if _GAP_FINDER else None
            if picked:
                said, used_ids, evidence = picked["said"], [], picked["evidence"]
            else:
                said = gap_line(gap_words, rng)
                used_ids, evidence = [], "缺口话（模板兜底：她的数据里没找到现成的）"
        else:
            said, used_ids = blabber(pool, rng)

    event = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "impulse": imp,
        "arousal": mood.get("arousal"),
        "fluency": mood.get("fluency"),
        "curiosity": mood.get("curiosity"),
        "said": said,
        "used_ids": used_ids,        # 这句话用到了哪些节点（学习钩子）
        "evidence": evidence or "",  # 检索式嘴留下的依据（分数/命中），模板嘴为空
        "reaction": "",              # 待回填：对方什么反应（v0.2 起由 learn() 写入）
    }
    _log(event)
    return event


def learn(event, graph, reaction):
    """
    反应回灌：对方什么反应 -> 真的改变她身体里的边（不是只写日志）。
    reaction: "接住"/"positive"/"+"  -> 她说的话被接住了：
                  用到的节点两两之间边变短（length 减小 = 变强）；
                  原本没边就新建一条短边（她学会了这个组合）。
              "冷场"/"negative"/"-"  -> 没人接：
                  用到的节点两两之间边变长（length 增大 = 变弱）；
                  原本没边不新建（没学会）。
    graph: 需提供 get_edge(a,b) / add_edge(a,b,length=...) 的图对象
           （RelayCognition 天然满足）。
    返回: 被改动边的列表 [(a, b, 旧length, 新length, 动作)]，没动返回 None。
    """
    pos = reaction in ("接住", "positive", "pos", "+", "+1", "1", 1, True)
    neg = reaction in ("冷场", "negative", "neg", "-", "-1", "0", 0, False)
    if not (pos or neg):
        return None
    used = list(dict.fromkeys(event.get("used_ids", [])))
    # 自指（"我自己"）只是话里的自我认知素材，不参与边的强化，避免污染图
    used = [u for u in used if u and u != "__self__"]
    if not used:
        return None
    # 先改"在意程度"这一层：被接住 → 更在意；冷场 → 没那么在意。
    # 为什么必须有这一层：边只改"用到的节点两两之间"，而一句刚说出口的话，那几个节点
    # 之间往往本来就没边，负面反馈于是空转（实测改了 0 条边）。importance 是图自己的货币，
    # 它降下去之后，维护轮的衰减/休眠会让她**自己**把这句话淡出嘴的句库——
    # 而不是靠我在黑名单里加一个词。
    factor = config.TALK_FB_IMPORTANCE_UP if pos else config.TALK_FB_IMPORTANCE_DOWN
    changed = []
    for nid in used:
        node = graph.nodes.get(nid) if hasattr(graph, "nodes") else None
        if node is None:
            continue
        old_imp = float(node.get("importance", 0.3))
        new_imp = round(min(1.0, max(0.02, old_imp * factor)), 4)
        if new_imp != old_imp:
            node["importance"] = new_imp
            node["fb"] = node.get("fb", 0) + 1
            changed.append((nid, None, old_imp, new_imp, "importance"))
    delta = -config.TALK_FB_STRENGTH if pos else config.TALK_FB_STRENGTH
    for i in range(len(used)):
        for j in range(i + 1, len(used)):
            a, b = used[i], used[j]
            e = graph.get_edge(a, b)
            if e:
                old = e["length"]
                new = round(max(0.1, old + delta), 3)
                e["length"] = new
                e["fb"] = e.get("fb", 0) + 1          # 反馈次数（她自己留的痕）
                # 2026-10-18：路过（hits）和"真的帮上忙"（successes/misses）分开记
                key = "successes" if pos else "misses"
                e[key] = int(e.get(key, 0)) + 1
                changed.append((a, b, old, new, "updated"))
            elif pos:
                # 接住了但还没边：学会这个组合，新建一条短边
                eid = graph.add_edge(a, b, length=config.TALK_FB_NEW_EDGE)
                ne = graph.edges.get(eid) if hasattr(graph, "edges") else None
                if ne is not None:
                    ne["successes"] = int(ne.get("successes", 0)) + 1
                changed.append((a, b, None, config.TALK_FB_NEW_EDGE, "created"))
    event["reaction"] = "接住" if pos else "冷场"
    _log(event)   # 日志留痕（观察窗）；学习本身已经发生在图里了
    return changed or None


def _log(event):
    """把一次开口写进 talk_log.txt（追加，永远不覆盖，日志是感觉器官）"""
    with open(config.TALK_LOG, "a", encoding="utf-8") as f:
        f.write(f"[{event['time']}] impulse={event['impulse']:.2f} "
                f"(arousal={event['arousal']} fluency={event['fluency']} "
                f"curiosity={event['curiosity']}) "
                f"said: {event['said']}"
                + (f"  |  via: {event['evidence']}" if event.get("evidence") else "")
                + (f"  |  reaction: {event['reaction']}" if event.get("reaction") else "")
                + "\n")


# ================= Demo =================
if __name__ == "__main__":
    import sys as _sys
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=== 话系统 v0.1 demo ===")
    demo_moods = [
        {"arousal": 0.85, "fluency": 0.90, "curiosity": 5},   # 兴奋又好奇 -> 想说
        {"arousal": 0.10, "fluency": 0.95, "curiosity": 0},   # 平静 -> 不想说
        {"arousal": 0.30, "fluency": 0.20, "curiosity": 1},   # 不顺 -> 烦躁 -> 想说
        {"arousal": 0.60, "fluency": 0.80, "curiosity": 2},   # 中等
    ]
    pool = ["经常在直播间发弹幕", "关注了好多主播", "直播簇", "喜欢画图展示想法", "画图簇"]
    for m in demo_moods:
        ev = maybe_talk(m, pool)
        imp = impulse(m)
        if ev:
            print(f"  冲动={imp:.2f} 触发 -> 她说了「{ev['said']}」")
        else:
            print(f"  冲动={imp:.2f} 未触发（低于阈值 {config.TALK_TRIGGER}）")
    print(f"\n日志已追加到 {config.TALK_LOG}")
