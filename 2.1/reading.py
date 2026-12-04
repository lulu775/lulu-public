# -*- coding: utf-8 -*-
"""让她"读"（reading.py）—— 修掉"知识从没被用过 → 一轮就睡"的死循环。

三条修复（对应上一轮查明的根因）：
  ① **读**：概念被激活时，把它直连的知识标为"读过"——usage_count+1、importance+0.02、
     status 改回 active（引擎自己的成长量与保命规则，不是我另造指标）；
  ② **出生分量抬到门槛之上**：见闻出生 importance 0.1 → 0.15（别让新知识一轮就跌破 0.1）；
  ③ **唤醒**：读到的知识若在休眠，直接唤醒（引擎有 dormant_wake_factor 的复活逻辑，
     缺的只是"有人去碰它"这个入口）。

用法：
  python reading.py --lift            # 一次性把现有见闻抬到出生分量
  python reading.py --rounds 2        # 拿她好奇清单/缺口账本当刺激，读两轮
  python reading.py --maintain        # 跑一轮维护，看睡着的是不是只剩词表
"""
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
BIRTH = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
GROWTH = 0.02                                        # 引擎 importance_growth
CONCEPT_SRC = ("pretrained", "概念", "词组")


def build_index(g):
    """概念名 → id；概念 id → 名下知识；**词 → 知识**（这一条才是读的入口）。

    为什么需要第三条：知识挂的是新闻实体概念（高考/组图/2010），她日常的刺激
    （吉他/摄影/深海）碰不到那些概念，所以只做"概念→知识"会读到 0 条。
    真正该发生的是：她想到一个话题 → 话题里的词去命中那些含同样词的知识 → 那些知识被她"读到"。
    """
    cname, c2k, w2k = {}, {}, {}
    eye = g.eye
    for nid, x in g.nodes.items():
        if x.get("source") in CONCEPT_SRC:
            cname.setdefault((x.get("name") or "").strip(), nid)
    for nid, x in g.nodes.items():
        if x.get("source") != WORLD:
            continue
        for t in (x.get("tags") or []):
            cid = cname.get(t)
            if cid is not None:
                c2k.setdefault(cid, []).append(nid)
                break
        for w in set(eye.grams(x.get("name") or "")):
            w = w.strip()
            if len(w) >= 2:
                w2k.setdefault(w, []).append(nid)
    return cname, c2k, w2k


def credit(g, kid):
    x = g.nodes.get(kid)
    if x is None:
        return False
    x["usage_count"] = int(x.get("usage_count", 0)) + 1
    x["importance"] = round(min(1.0, float(x.get("importance", BIRTH)) + GROWTH), 4)
    if x.get("status") == "dormant":
        x["status"] = "active"
        x.pop("dormant_since", None)
        return True
    return False


def read(g, stimulus, verbose=False, cap=20):
    """读：① 激活的概念 → 它名下的知识；② 刺激里的词 → 含同样词的知识（这条是主路）。"""
    _cname, c2k, w2k = build_index(g)
    pool = g.respond_pool(str(stimulus)[:24])
    got = []
    for cid in [k for k, _v in sorted(pool.items(), key=lambda kv: -kv[1])[:12] if k in c2k]:
        got += c2k[cid][:10]
    for w in set(g.eye.grams(str(stimulus)[:24])):
        w = w.strip()
        if len(w) >= 2 and w in w2k:
            got += w2k[w][:6]
    seen, n, woke = set(), 0, 0
    for kid in got:
        if kid in seen or n >= cap:
            continue
        seen.add(kid)
        if credit(g, kid):
            woke += 1
        n += 1
    if verbose:
        print(f"  [读] 「{str(stimulus)[:12]}」→ 读到 {n} 条，唤醒 {woke} 条")
    return n, woke


def main():
    g = run_v21.load_or_build_graph()
    _cname, c2k, total = build_index(g)
    print(f"知识 {total} 条挂在 {len(c2k)} 个概念上")
    if "--lift" in sys.argv:
        lifted = 0
        for nid, x in g.nodes.items():
            if x.get("source") == WORLD and float(x.get("importance", 0)) < BIRTH:
                x["importance"] = BIRTH
                lifted += 1
        print(f"[lift] {lifted} 条知识抬到出生分量 {BIRTH}")
    rounds = 0
    if "--rounds" in sys.argv:
        rounds = int(sys.argv[sys.argv.index("--rounds") + 1])
    stim = []
    for fn in ("curious_list.txt", "gap_log.json"):
        p = os.path.join(HERE, fn)
        if not os.path.exists(p):
            continue
        stim += (list(json.load(open(p, encoding="utf-8")).keys()) if fn.endswith(".json")
                 else [x.strip() for x in open(p, encoding="utf-8") if x.strip()])
    life = [x for x in (y.get("name") or "" for y in g.nodes.values() if y.get("source") == "对话")]
    stim += [s for s in life[::max(1, len(life) // 20)][:20] if s]
    stim = list(dict.fromkeys(s for s in stim if 1 < len(s) <= 12))[:40]
    for i in range(rounds):
        n = woke = 0
        for s in stim:
            a, b = read(g, s)
            n += a
            woke += b
        print(f"[read 第{i+1}轮] 刺激 {len(stim)} 个｜读到 {n} 条｜唤醒 {woke} 条")
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    if "--maintain" in sys.argv:
        r = subprocess.run([sys.executable, "run_v21.py", "--maintain"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        for ln in r.stdout.splitlines():
            if any(k in ln for k in ("【规模】", "【遗忘】", "转休眠", "衰减")):
                print("   ", ln.strip())
    print("已存盘")


if __name__ == "__main__":
    main()
