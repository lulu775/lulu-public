# -*- coding: utf-8 -*-
"""用进废退（useit.py）—— 每轮跑完自动结算：碰过的加权，没碰到的衰减。

为什么单独一个模块：这条机制要能被动开关、能单独跑、能留痕，不该散在轮里。
设计（尽量贴项目初衷"重要性 = 对抗衰落的能力"，而不是我另造指标）：
  · 进：她这一轮**激活到的**节点、**说过的话**里出现的节点 → importance × UP；
  · 退：其余"知识/词表"节点 → importance × DOWN，但**不压到出生值 0.1 以下**
    （一轮就打穿会让七千多个词同时休眠，词表当场塌掉；分层要靠多轮慢慢来）；
  · 只动 importance，不动边、不删节点——休眠与回收仍归她自己的维护轮。

用法：
  python useit.py            # 单独跑一次（用好奇清单+缺口账本+生活抽样当刺激）
  from useit import settle; settle(g, touched=[...])   # 轮末自动调用
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config                                        # noqa: E402

UP = getattr(config, "USEIT_UP", 1.10)
DOWN = getattr(config, "USEIT_DOWN", 0.92)
FLOOR = getattr(config, "USEIT_FLOOR", 0.1)
TOPK = getattr(config, "USEIT_TOPK", 12)
SOFT = (getattr(config, "SOURCE_RESOURCE", "资料"), getattr(config, "SOURCE_WORLD", "见闻"),
        getattr(config, "SOURCE_LEXICON", "词表"))


def settle(g, touched=(), stim=None, verbose=False):
    """结算一轮。touched 是这一轮她真正用到的东西（节点 id 或说过的句子）。"""
    touch = set(t for t in touched if isinstance(t, str) and t.startswith("N-"))
    words = [t for t in touched if isinstance(t, str) and not t.startswith("N-")]
    for s in (stim or []) + words:                    # 她说过/被刺激到的词 → 激活一圈
        try:
            pool = g.respond_pool(str(s)[:24])
        except Exception:                             # noqa: BLE001
            continue
        touch.update(k for k, _v in sorted(pool.items(), key=lambda kv: -kv[1])[:TOPK])
    up = down = 0
    for nid, x in g.nodes.items():
        if x.get("source") not in SOFT:
            continue
        cur = float(x.get("importance", FLOOR))
        if nid in touch:
            x["importance"] = round(min(1.0, cur * UP), 4)
            up += 1
        else:
            x["importance"] = round(max(FLOOR, cur * DOWN), 4)
            down += 1
    if verbose:
        print(f"  [用进废退] 进 {up}｜退 {down}")
    return {"up": up, "down": down}


def main():
    import run_v21
    g = run_v21.load_or_build_graph()
    stim = []
    for f in ("curious_list.txt", "gap_log.json"):
        p = os.path.join(HERE, f)
        if not os.path.exists(p):
            continue
        stim += (list(json.load(open(p, encoding="utf-8")).keys()) if f.endswith(".json")
                 else [x.strip() for x in open(p, encoding="utf-8") if x.strip()])
    life = [x for x in (y.get("name") or "" for y in g.nodes.values() if y.get("source") == "对话")]
    stim += [s for s in life[::max(1, len(life) // 30)][:30] if s]
    stim = list(dict.fromkeys(s for s in stim if 1 < len(s) <= 12))[:60]
    r = settle(g, stim=stim, verbose=True)
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    print(f"结算完成：进 {r['up']}｜退 {r['down']}｜已存盘")


if __name__ == "__main__":
    main()
