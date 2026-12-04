# -*- coding: utf-8 -*-
"""让她讲出来（selfanswer.py，2026-10-18）。

她只有检索嘴，不会生成。所以这里**不生成任何新句子**：
  ① 拿问题去问她的响应函数，取最相关的 1~3 张教学/自省卡；
  ② 每张卡按「标题：正文」拆开，正文按句号/分号切；
  ③ 取第一句（是什么）+ 第一句含"因为/所以/好处/坏处/代价/否则"的（为什么/怎么做）；
  ④ 原样拼起来，每句都标出处（卡 id + 相关度）。
最后有一道自检：回答里的每个分句必须能在某张卡原文里找到，否则算"生成了"，判 FAIL。

用法：
  python selfanswer.py --ask "缓存失效是什么"
  python selfanswer.py --check        # 跑默认 12 题，检查是否全部可追溯
"""
import argparse
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import run_v21                                       # noqa: E402

WORLD = "见闻"
WHY_KEYS = ("因为", "所以", "好处", "坏处", "代价", "否则", "必须", "不是", "而是")
# 标题命中不算"怎么/什么/我的"这种通用词；只认稀有词或她还没学过的词
TITLE_STOP = {"怎么", "什么", "为什么", "哪些", "我的", "自己", "一个", "可以",
              "现在", "时候", "然后", "为什么", "是不是"}
QUESTIONS = [
    "我的嘴怎么挑句子？",
    "一轮的调用链是什么？",
    "我的图里有哪些字段？",
    "配置在哪里调？",
    "缓存失效是什么？",
    "我为什么会说出主人的命令？",
    "我有哪些模块？",
    "relay_cognition 是干什么的？",
    "我的重要性 importance 怎么变化？",
    "休眠之后还能醒吗？",
    "我的句库为什么只吃经历节点？",
    "我犯过的仪器错误有哪些？",
]


def candidates(g):
    out = []
    for nid, n in g.nodes.items():
        tags = set(n.get("tags") or [])
        name = (n.get("name") or "").strip()
        if not name or "提问" in tags:
            continue
        if "这句话不该说" in name or "我自己发现说错了一句" in name:
            continue
        if n.get("source") == WORLD and (tags & {"教学", "自述"}):
            out.append((nid, name))
        elif n.get("source") == "反馈" and (tags & {"自省", "说话人", "数据", "真因", "修复", "方法论"}):
            out.append((nid, name))
    return out


def clauses(body):
    parts = [p.strip() for p in re.split(r"[。；]", body) if p.strip()]
    return [p for p in parts if len(p) >= 6]


def coverage(g, q, nid):
    """问题里的稀有词，有多少落在这张卡上（tags+名字+内容一起算，按问题质量归一）。"""
    qg = {x for x in g.eye.gramset(q) if len(x) >= 2}
    if not qg:
        return 0.0
    cg = g.eye.gramset(g.node_text(nid))
    shared = qg & cg
    if not shared:
        return 0.0
    # 只靠"怎么/我/的"这种高频词撞上的不算；至少要有共享的稀有词（idf≥3）
    if not any(g.eye.idf(x) >= 3.0 for x in shared):
        return 0.0
    num = sum(g.eye.idf(x) for x in shared)
    den = sum(g.eye.idf(x) for x in qg) or 1.0
    return num / den


def focus_terms(g, q):
    """问题里最该被回答的几个词（按 idf 从高到低；她没学过的词按最稀有算）。"""
    toks = [t for t in g.eye.tokenizer(q) if len(t) >= 2 and t not in TITLE_STOP]
    if not toks:
        toks = [x for x in g.eye.gramset(q) if len(x) >= 2]
    def w(t):
        return 8.0 if t not in g.eye._idf else g.eye.idf(t)
    return sorted(set(toks), key=lambda t: -w(t))[:3]


def score_cards(g, q, cards):
    """给每张卡打分并排序，返回 ([(score, nid, name, title_hit)], focus)。"""
    focus = focus_terms(g, q)
    scored = []
    for nid, name in cards:
        s = coverage(g, q, nid)
        text = g.node_text(nid)
        # 问题里最稀有的词落在哪张卡上，哪张就加分（不问"标题像不像"）
        if any(t in text for t in focus):
            s += 0.4
        # 如果"最该被回答的那个词"就在标题里，再加一档（休眠 → 《休眠不是死》）
        if focus and focus[0] in name.split("：", 1)[0]:
            s += 0.3
        if s > 0:
            scored.append((s, nid, name, False))
    # 问到具体模块名时，先给它的卡加一档（她当然知道自己的模块叫什么）
    for i, (s, nid, name, th) in enumerate(scored):
        stem = name.split("：", 1)[0].strip()
        if stem and stem in q and len(stem) >= 5:
            scored[i] = (s + 0.5, nid, name, True)
    scored.sort(key=lambda x: -x[0])
    return scored, focus


def answer(g, q, cards, top=2):
    scored, _focus = score_cards(g, q, cards)
    picked = [x for x in scored[:top] if x[0] >= 0.05]
    # 标题直接命中，就只讲那一张（避免用"怎么/我"这种高频词撞上的联想卡凑数）
    if picked and picked[0][3]:
        picked = picked[:1]
    lines, cites = [], []
    for s, nid, name, _th in picked:
        title, _, body = name.partition("：")
        if not body:
            title, body = "我记得", name
        cs = clauses(body)
        if not cs:
            continue
        chosen = [cs[0]]
        for c in cs[1:]:
            if any(k in c for k in WHY_KEYS):
                chosen.append(c)
                break
        lines.append(f"· {title}：{'；'.join(chosen)}。")
        cites.append((nid, s))
    return lines, cites


def extractive(lines, cards):
    names = [name for _nid, name in cards]
    for ln in lines:
        body = ln.split("：", 1)[1].rstrip("。") if "：" in ln else ln
        for part in body.split("；"):
            p = part.strip()
            if p and not any(p in nm for nm in names):
                return False, p
    return True, ""


def main():
    ap = argparse.ArgumentParser(description="让她用自己的卡讲出来（检索式，不生成）")
    ap.add_argument("--ask", default=None, help="问一个问题")
    ap.add_argument("--check", action="store_true", help="跑默认题集并检查可追溯性")
    args = ap.parse_args()

    g = run_v21.load_or_build_graph()
    cards = candidates(g)
    print(f"可用卡 {len(cards)} 张\n")

    if args.ask:
        lines, cites = answer(g, args.ask, cards)
        print(f"问：{args.ask}")
        if not lines:
            print("答：我自己的卡里没有讲到这个。")
        else:
            print("答（全部来自我自己的卡）：")
            for ln in lines:
                print("  " + ln)
            print("依据：" + "、".join(f"{nid}({s:.2f})" for nid, s in cites))
        ok, bad = extractive(lines, cards)
        print(f"可追溯：{'PASS' if ok else 'FAIL: ' + bad}")
        return 0 if ok else 1

    # --check：默认题集
    ok_n = ext_n = 0
    for q in QUESTIONS:
        lines, cites = answer(g, q, cards)
        ok, bad = extractive(lines, cards)
        ok_n += bool(lines)
        ext_n += ok
        print(f"问：{q}")
        if not lines:
            print("  答：没有卡讲到这个")
        else:
            for ln in lines:
                print("  " + ln)
            print("  依据：" + "、".join(f"{nid}({s:.2f})" for nid, s in cites))
        if not ok:
            print(f"  [FAIL] 这一句不在任何卡里：{bad}")
    print(f"\n答得出：{ok_n}/{len(QUESTIONS)}｜可追溯：{ext_n}/{len(QUESTIONS)}")
    return 0 if ok_n == len(QUESTIONS) and ext_n == len(QUESTIONS) else 1


if __name__ == "__main__":
    sys.exit(main())
