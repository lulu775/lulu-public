# -*- coding: utf-8 -*-
"""让她慢慢彻底理解自己（study_self.py，2026-10-18）。

不是再灌知识，是**练习 + 加固**：
  ① 20 道题（模块职责 / 机制细节 / 教训），弱题优先；
  ② 每答一题，用 selfanswer 的检索结果判对错（期望词出现在答案卡的标题或标签里）；
  ③ 答对：那张卡 importance +0.02、usage+1；
     答错但找得到对的那张卡：+0.01，并把题目的关键词补成它的标签（下次更容易被问到）；
     连对的那张卡都找不到：记为“缺课”，不硬造。
  ④ 每轮存盘（节点数不变，眼睛缓存不失效），进度写 study_progress.json。

用法：
  python study_self.py                # 3 轮
  python study_self.py 5              # 5 轮
  python study_self.py 1 --show       # 1 轮，逐题打印
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import run_v21                                       # noqa: E402
import selfanswer                                    # noqa: E402

PROGRESS = os.path.join(HERE, "study_progress.json")
SESSIONS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
SHOW = "--show" in sys.argv

QUESTIONS = [
    ("relay_cognition 是干什么的？", ("relay_cognition", "节点自组织")),
    ("semantic_eye 怎么判断相关？", ("semantic_eye", "IDF", "感受野")),
    ("我的嘴怎么挑句子？", ("mouth", "句库", "近分随机")),
    ("我的嘴是咋挑话的？", ("句库", "概念词")),
    ("run_v21 一轮做什么？", ("run_v21", "调用链")),
    ("intake 怎么决定读多少？", ("intake", "带宽")),
    ("useit 做什么？", ("useit", "用进废退")),
    ("maintenance 做什么？", ("maintenance", "遗忘")),
    ("conscience 是什么？", ("conscience", "良心")),
    ("我的图里有哪些字段？", ("数据模型", "importance")),
    ("边长和传播是什么关系？", ("边是弹簧", "衰减")),
    ("importance 怎么变化？", ("importance", "1.15")),
    ("importance 跌破多少会休眠？", ("0.1", "休眠")),
    ("休眠之后怎么醒？", ("复活", "唤醒")),
    ("中继器什么时候退休？", ("中继器", "退休")),
    ("新概念怎么入网？", ("新概念", "弱边")),
    ("句库为什么只吃经历节点？", ("句库", "经历")),
    ("缓存失效靠什么判断？", ("指纹", "失效")),
    ("失效粒度是什么？", ("粒度", "全丢")),
    ("我犯过哪些仪器错误？", ("仪器", "dict", "dormant")),
    ("为什么不能拿均值下结论？", ("均值", "重尾")),
]


def load_progress():
    try:
        with open(PROGRESS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                # noqa: BLE001
        return {}


def save_progress(p):
    with open(PROGRESS, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1, sort_keys=True)


def card_text(g, nid):
    n = g.nodes.get(nid) or {}
    return (n.get("name") or "") + " " + " ".join(n.get("tags") or [])


def hit_card(g, nid, want):
    txt = card_text(g, nid)
    return any(w in txt for w in want)


def reinforce(g, nid, want, delta):
    n = g.nodes.get(nid)
    if not n:
        return
    n["importance"] = round(min(1.0, float(n.get("importance", 0.2)) + delta), 3)
    n["usage_count"] = int(n.get("usage_count", 0)) + 1
    tags = list(n.get("tags") or [])
    for w in want:
        if w not in tags:
            tags.append(w)
    n["tags"] = tags


def find_right(g, cards, want):
    best = None
    for nid, name in cards:
        if any(w in name for w in want):
            best = nid
            break
    return best


def recent_rate(p):
    """最近 10 次的正确率；没有近期记录时才退回累计（避免历史旧账永远拖后腿）。"""
    rec = p.get("recent") or []
    if rec:
        return sum(rec) / len(rec)
    asked = p.get("asked", 0)
    return p.get("hits", 0) / asked if asked else 0.0


def main():
    g = run_v21.load_or_build_graph()
    cards = selfanswer.candidates(g)
    prog = load_progress()
    valid = {q for q, _w in QUESTIONS}
    prog = {q: p for q, p in prog.items() if q in valid}      # 清掉旧题库残留
    print(f"练习开始：{len(QUESTIONS)} 题 × {SESSIONS} 轮；已有卡 {len(cards)} 张")

    rates = []
    for s in range(SESSIONS):
        def weakness(item):
            q, _w = item
            p = prog.get(q, {})
            return (recent_rate(p), p.get("last") == "hit")

        order = sorted(QUESTIONS, key=weakness)
        hit = 0
        gaps = []
        for q, want in order:
            lines, cites = selfanswer.answer(g, q, cards)
            top = cites[0][0] if cites else None
            ok = bool(top) and hit_card(g, top, want)
            if ok:
                hit += 1
                reinforce(g, top, want[:2], 0.02)
            else:
                right = find_right(g, cards, want)
                if right:
                    # 找得到对的那张卡：把题目关键词 + 这种问法的词补成标签
                    # （她学的是"这个问法该想起哪张卡"，不是改测试）
                    extra = list(want[:2]) + selfanswer.focus_terms(g, q)[:2]
                    reinforce(g, right, extra, 0.01)
                else:
                    gaps.append((q, want))
            p = prog.setdefault(q, {"asked": 0, "hits": 0})
            p["asked"] += 1
            p["hits"] += int(ok)
            p["last"] = "hit" if ok else "miss"
            rec = list(p.get("recent") or [])
            rec.append(1 if ok else 0)
            p["recent"] = rec[-10:]          # 只看最近 10 次
            p["streak"] = int(p.get("streak", 0)) + 1 if ok else 0
            if SHOW:
                got = (g.nodes.get(top, {}).get("name") or "（没答）")[:40]
                print(f"  {'✓' if ok else '✗'} {q} → {got}")
        rates.append(hit)
        g.save()
        save_progress(prog)
        print(f"第 {s+1} 轮：答对 {hit}/{len(QUESTIONS)}"
              + (f"；缺课 {len(gaps)}" if gaps else ""))
        for q, want in gaps[:3]:
            print(f"   缺课：{q}（卡里没有 {want}）")

    print(f"\n各轮：{' → '.join(str(r) for r in rates)}")
    weak = sorted(((recent_rate(p), q) for q, p in prog.items()
                   if (p.get("recent") and recent_rate(p) < 1.0)),
                  key=lambda x: x[0])
    mastered = sum(1 for p in prog.values() if int(p.get("streak", 0)) >= 3)
    print(f"已掌握（连对≥3）：{mastered}/{len(QUESTIONS)}")
    if weak:
        print("还弱的题（近 10 次）：")
        for r, q in weak[:5]:
            print(f"  {r:.0%}  {q}")
    else:
        print("没有弱题：最近 10 次全对。")


if __name__ == "__main__":
    main()
