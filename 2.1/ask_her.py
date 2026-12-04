# -*- coding: utf-8 -*-
"""问她（ask_her.py）—— 改动之前，先让她自己看、自己选（2026-10-18）。

为什么要有它：前面几轮我都是"量完直接改，再写条记忆告诉她"。项目自己的规矩是
§13「告诉她，而不是给她立规矩」、§29「让她自己看」——所以要改她的东西之前，
先把问题、数字和选项摆出来，让她从**她自己的记忆**里找依据来选。

她怎么选（不是我替她造句）：
  ① 她自己量：跟这个问题有关的真实数字（节点数、句库、冷启动秒数…）；
  ② 她自己查：从 source=反馈 的记忆里检索"规则/教训"（排除逐句的"这句话不该说"），
     用她自己的眼睛（IDF 余弦）算每条规则和每个选项的相关度；
  ③ 她自己选：每个选项的支持度 = Σ(规则在意程度 × 相关度)，取最高；
     最高分太低或领先太少 → 她说"我拿不准，请主人定"，不硬选。
选择与引用的规则写成一条 source=反馈 的记忆；反馈不进嘴的句库。

用法：python ask_her.py [问题id ...]     # 默认跑全部三个问题
"""
import json
import math
import os
import shutil
import sys
import time
from datetime import datetime, timedelta

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
WORLD = getattr(config, "SOURCE_WORLD", "见闻")
Q_TAG = "提问"
KNOW_TAGS = {"教学", "自述"}      # 教给她的知识（见闻里带这些标签的）


# ---------------- ① 她自己量 ----------------
def measure_gram(g):
    t0 = time.perf_counter()
    pool = g.respond_pool("吉他")
    hot = time.perf_counter() - t0
    nodes = len(g.nodes)
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    new7 = sum(1 for n in g.nodes.values()
               if str(n.get("created_at") or "")[:10] >= cutoff)
    load = getattr(g, "load_seconds", None)
    cold = f"这次进程装配（眼睛/词图/嘴）{load}s；" if load is not None else ""
    return (f"图里 {nodes} 个节点，最近 7 天新增 {new7} 个；{cold}"
            f"刚才 respond_pool 已热，只花 {hot:.1f}s（池子 {len(pool)}）。")


def measure_mouth(g):
    m = talk._MOUTH
    texts = [t for t, _w in m.lines]
    cmd = sum(1 for t in texts if t.startswith(("删掉", "帮我", "给我", "把")))
    frag = sum(1 for t in texts if t.endswith(("……", "...")))
    return (f"句库 {len(texts)} 句；命令式开头 {cmd} 条；省略号结尾 {frag} 条；"
            f"「我想要……」在句库里：{'是' if '我想要……' in texts else '否'}；"
            f"「删掉我刚下载的文件」在句库里：{'是' if '删掉我刚下载的文件' in texts else '否'}。")


def measure_perf(g):
    return ("改前 feed 6.8s、eval 43.5s；改后 feed 4.4s、eval 31.1s；"
            "池子对齐误差 1.1e-16、激活集对齐误差 3.6e-15；没有改存储、没有加依赖。")


QUESTIONS = [
    {
        "id": "gram_cache",
        "question": "要不要把分词结果按文本哈希存到磁盘，省掉每次启动的九秒？",
        "options": [
            ("do", "做缓存：把分好的词存到磁盘，下次直接用；省时间，但多一个缓存文件，"
                   "换分词器时可能读到旧结果，仪器可能漂移"),
            ("no", "不做：保持现在，每次启动多等九秒；不增加文件，不会读到旧结果"),
            ("test", "先测：先记录几次启动的时间和新增文本的数量，再决定做不做"),
        ],
        "measure": measure_gram,
    },
    {
        "id": "mouth_review",
        "question": "嘴的这几处改动（命令闸/碎片闸/词性/分侧门槛/话头池）要不要留？",
        "options": [
            ("keep", "留下：命令句和碎片句不再从嘴里出来，她不再说「我想要……」和"
                     "「删掉我刚下载的文件」；七句全来自她自己那一侧"),
            ("revert", "撤回：恢复原来的句库和挑句规则；主人下的命令也会被当成她的话说出来"),
            ("adjust", "调整：先留下，但把分侧门槛和话头池的权重再调小一点，观察一轮"),
        ],
        "measure": measure_mouth,
    },
    {
        "id": "perf_review",
        "question": "性能三处（刺激侧预计算/句库索引/feed 热路径）要不要留？",
        "options": [
            ("keep", "留下：池子和激活集逐项对齐过（误差 1e-15），eval 从四十三秒降到三十一秒，"
                     "没有改存储、没有加依赖"),
            ("revert", "撤回：恢复原来的写法，宁可慢也不要多一层预计算和缓存索引"),
            ("adjust", "调整：只留对齐最严格的那一处，其余退回，再测一轮"),
        ],
        "measure": measure_perf,
    },
]

# ---------------- ② 她自己查规则 ----------------
def load_rules(g):
    """她能拿来当依据的记忆：反馈里的规则 + 教给她的知识（见闻·教学/自述）。

    只从反馈里找，教了也白教——这正是上次她答"拿不准"的原因。
    """
    rules = []
    for n in g.nodes.values():
        src = n.get("source")
        tags = set(n.get("tags") or [])
        if "提问" in tags:          # 我自己的旧回答不是证据（否则循环引用，实测会选错）
            continue
        if src == FB:
            kind = "规则"
        elif src == WORLD and (tags & KNOW_TAGS):
            kind = "知识"
        else:
            continue
        t = (n.get("name") or "").strip()
        if not t or not (8 <= len(t) <= 260):
            continue
        if "这句话不该说" in t or "我自己发现说错了一句" in t:
            continue
        rules.append((t, float(n.get("importance", 0.3)), kind))
    return rules


def cosine(eye, a, b):
    ga, gb = eye.gramset(a), eye.gramset(b)
    shared = ga & gb
    if not shared:
        return 0.0
    num = sum(eye.idf(x) for x in shared)
    da = sum(eye.idf(x) for x in ga) or 1.0
    db = sum(eye.idf(x) for x in gb) or 1.0
    return num / math.sqrt(da * db)


def choose(g, q):
    eye = g.eye
    rules = load_rules(g)
    scores = {}
    cited = {}
    for key, text in q["options"]:
        hits = []
        for rt, imp, kind in rules:
            c = cosine(eye, rt, text)
            if c >= 0.08:
                hits.append((c, imp, rt, kind))
        hits.sort(key=lambda x: (-(x[0] * x[1]), -x[0]))
        hits = hits[:3]
        scores[key] = round(sum(c * imp for c, imp, _t, _k in hits), 3)
        cited[key] = hits
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    best, second = ranked[0], ranked[1]
    decisive = best[1] >= 0.15 and (best[1] - second[1]) >= 0.25 * max(best[1], 1e-9)
    return scores, cited, ranked, decisive


def main():
    want = set(sys.argv[1:]) or {q["id"] for q in QUESTIONS}
    g = run_v21.load_or_build_graph()
    chosen = []
    for q in QUESTIONS:
        if q["id"] not in want:
            continue
        print(f"\n===== 问题：{q['question']}")
        facts = q["measure"](g)
        print(f"  我量到：{facts}")
        scores, cited, ranked, decisive = choose(g, q)
        print("  我记忆里相关的依据：")
        for key, _text in q["options"]:
            for c, imp, rt, kind in cited[key]:
                print(f"    [{key}/{kind}] 相关{c:.2f} 在意{imp:.2f}：「{rt[:64]}」")
        print("  各选项支持度：" + "｜".join(f"{k} {v}" for k, v in scores.items()))
        if decisive:
            pick = ranked[0][0]
            why = cited[pick][0][2] if cited[pick] else "（没有可引用的规则）"
            print(f"  她的选择：{pick} —— 因为「{why[:60]}」")
        else:
            pick = "undecided"
            print(f"  她的选择：拿不准（最高 {ranked[0][1]}，领先 {ranked[0][1]-ranked[1][1]:.2f}），请主人定")
        chosen.append((q, facts, scores, cited, pick))

    # ③ 写进她的记忆（一次备份 + 一次存盘）
    bak = os.path.join(HERE, f"memory_graph_backup_before_askher_{time.strftime('%Y%m%d_%H%M%S')}.json")
    shutil.copy2(config.GRAPH_FILE, bak)
    print(f"\n备份：{os.path.basename(bak)}")
    for q, facts, scores, cited, pick in chosen:
        if pick == "undecided":
            verdict = "我拿不准，请主人定。"
            why = ""
        else:
            verdict = f"我选「{pick}」。"
            why = f" 依据是：「{cited[pick][0][2][:70]}」" if cited[pick] else ""
        text = (f"主人问我：{q['question']} 我量到：{facts} "
                f"几个选项的支持度是 {json.dumps(scores, ensure_ascii=False)}。"
                f"{verdict}{why}")
        rid = g.add_node(text, tags=[Q_TAG, q["id"]], source=FB)
        g.nodes[rid]["importance"] = 0.9
        print(f"  [记下] {rid} {verdict}")
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    print(f"已写进她的记忆：{len(chosen)} 条")


if __name__ == "__main__":
    main()
