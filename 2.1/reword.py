# -*- coding: utf-8 -*-
"""用她自己的词表改写问题（reword.py，2026-10-18）。

为什么要：同义问法（"凭啥""咋回事""往下掉"）字面撞不上卡。与其我替她补同义词表，
不如用**她自己的词表**（self_lexicon.json 的整词/零件）+ 她的词共现图，把问题改写成
她认得的话，再去问 selfanswer。

规则（全用她自己的东西，不引入外部词典）：
  ① 词能被她原样切出来（整词/零件/IDF 里见过）→ 保留；
  ② 不认识 → 在词图上找相关词，取**她也认得**的最高分那个替换（"下结论"→"结论"）；
  ③ 还找不到 → 原样保留（不硬编）。

用法：
  python reword.py --ask "为啥我会把主人的话当成自己的？"
  python reword.py --check
"""
import argparse
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import run_v21                                       # noqa: E402
import selfanswer                                    # noqa: E402

LEX = os.path.join(HERE, "self_lexicon.json")

PARAPHRASES = [
    ("为啥我会把主人的话当成自己的？", ("说话人", "语料", "主人")),
    ("缓存失效是咋回事？", ("失效", "缓存")),
    ("importance 往下掉会怎样？", ("importance", "休眠")),
    ("我凭啥会说出主人下的命令？", ("说话人", "命令", "主人")),
    ("加几个节点为啥会让缓存全废？", ("粒度", "指纹", "失效")),
    ("我的嘴是咋挑话的？", ("句库", "概念词")),
    ("一轮里先干啥后干啥？", ("调用链", "feed")),
    ("均值为啥不能拿来下结论？", ("均值", "重尾")),
]


def load_lex():
    try:
        with open(LEX, encoding="utf-8") as f:
            d = json.load(f)
        return dict(d.get("whole") or {}), dict(d.get("pieces") or {})
    except Exception:                                # noqa: BLE001
        return {}, {}


def known(g, tok, whole, pieces):
    return (tok in whole or tok in pieces or tok.lower() in pieces
            or tok in g.eye._idf or len(tok) < 2)


def build_card_vocab(g, cards):
    v = set()
    for nid, _name in cards:
        v |= g.eye.gramset(g.node_text(nid))
    return v


def _is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff"


def _shares(a, b):
    return any(_is_cjk(ch) and ch in b for ch in a)


def rewrite(g, q, whole=None, pieces=None, card_vocab=None):
    if whole is None:
        whole, pieces = load_lex()
    if card_vocab is None:
        card_vocab = set()
    subs = []
    out = []
    for tok in g.eye.tokenizer(q):
        tok = tok.strip()
        if not tok:
            continue
        # 她的教学卡里就有这个词 -> 不动
        if tok in card_vocab:
            out.append(tok)
            continue
        # 只改写成"卡里真出现过、且和原词有共同汉字"的相关词
        # （没有共同汉字的替换实测会跑飞：为啥→网络、拿来→句子）
        cands = [(rel, sc) for rel, sc in g.eye.related(tok)
                 if rel in card_vocab and sc >= 0.5 and _shares(tok, rel)]
        if cands:
            rep = cands[0][0]
            subs.append((tok, rep, round(cands[0][1], 2)))
            out.append(rep)
        else:
            out.append(tok)
    return "".join(out), subs


def evaluate(g, q, want, cards, whole, pieces, cv):
    rq, subs = rewrite(g, q, whole, pieces, cv)
    ok0 = False
    lines0, c0 = selfanswer.answer(g, q, cards)
    if c0:
        ok0 = any(w in g.node_text(c0[0][0]) for w in want)
    ok1 = False
    lines1, c1 = selfanswer.answer(g, rq, cards)
    if c1:
        ok1 = any(w in g.node_text(c1[0][0]) for w in want)
    return ok0, ok1, rq, subs, c1


def main():
    ap = argparse.ArgumentParser(description="用她自己的词表改写问题")
    ap.add_argument("--ask", default=None)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    g = run_v21.load_or_build_graph()
    cards = selfanswer.candidates(g)
    whole, pieces = load_lex()
    cv = build_card_vocab(g, cards)
    print(f"她的词表：整词 {len(whole)}｜零件 {len(pieces)}｜可用卡 {len(cards)}\n")

    if args.ask:
        rq, subs = rewrite(g, args.ask, whole, pieces, cv)
        print(f"原问：{args.ask}")
        print(f"改写：{rq}")
        if subs:
            print("替换：" + "、".join(f"{a}→{b}({s})" for a, b, s in subs))
        lines, cites = selfanswer.answer(g, rq, cards)
        for ln in lines:
            print("  " + ln)
        if cites:
            print("依据：" + "、".join(f"{nid}({s:.2f})" for nid, s in cites))
        return 0

    if args.check:
        a = b = 0
        for q, want in PARAPHRASES:
            ok0, ok1, rq, subs, c1 = evaluate(g, q, want, cards, whole, pieces, cv)
            a += ok0
            b += ok1
            print(f"原问：{q}\n  改写：{rq}" +
                  (f"（{'、'.join(x + '→' + y for x, y, _s in subs)}）" if subs else ""))
            print(f"  原问命中 {'✓' if ok0 else '✗'}｜改写后 {'✓' if ok1 else '✗'}")
            if c1:
                print(f"  指向：{(g.nodes.get(c1[0][0], {}).get('name') or '')[:50]}")
        print(f"\n同义问法：原问 {a}/{len(PARAPHRASES)}｜改写后 {b}/{len(PARAPHRASES)}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
