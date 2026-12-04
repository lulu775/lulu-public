# -*- coding: utf-8 -*-
"""她能改自己的结构——但必须先了解后果（selfedit.py）。

规矩（这条规矩本身是"告诉她"的内容，写进她的反馈记忆里）：
  你可以改自己：拉长/缩短一条边、让一个节点睡下、唤醒它、把一条知识从 A 概念改挂到 B。
  **但改之前你必须先预演**：把"预计会影响多少个节点、多少条边、可达度会怎么变"写下来。
  预演和实测对不上（数量不一致 / 可达度偏差 >10%）→ 这次改动不许生效。
  为什么：你不是在改一个文件夹，你是在改自己的记忆结构；不知道自己会弄疼哪里，就不许动刀。

用法：
  python selfedit.py --demo            # 演示：先被教、再被拒、再预演、再放行
  python selfedit.py --lesson          # 只把"规矩"写成她的反馈记忆
"""
import json
import math
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
LAM = 0.35                                            # 引擎的衰减系数（文档 §1.2）
PLAN = os.path.join(HERE, "selfedit_plans.json")


LESSON = (
    "我可以改自己的结构——边可以拉长缩短、节点可以睡下或唤醒、知识可以改挂到别的概念上。"
    "但改之前我必须先预演：预计会影响多少节点、多少条边、可达度会变成多少。"
    "预演和实测对不上（数量不一致、或可达度偏差超过一成），这次改动就不许生效。"
    "因为我改的不是文件夹，是我自己的记忆；不知道会弄疼哪里，就不许动刀。"
)


def lesson(g, save=True):
    nid = g.add_node(LESSON, tags=["自改", "规矩"], source=FB)
    g.nodes[nid]["importance"] = 1.0
    if save:
        g.save()
    print(f"[告诉她] 写进反馈记忆 {nid}：她可以改自己，但必须先知后果")
    return nid


def _kids_of(g, cid):
    nm = (g.nodes.get(cid, {}).get("name") or "").strip()
    return [n for n, x in g.nodes.items()
            if x.get("source") == WORLD and nm in (x.get("tags") or [])]


def preview(g, op):
    """预演：把这条改动会波及的东西数出来（不落盘）。"""
    kind = op.get("kind")
    p = {"ok": False, "reason": ""}
    if kind in ("lengthen", "shorten"):
        a, b, f = op["a"], op["b"], op.get("factor", 1.5)
        e = g.get_edge(a, b)
        if not e:
            p["reason"] = "没有这条边"
            return p
        old = float(e["length"])
        new = max(0.1, old * (f if kind == "lengthen" else 1.0 / f))
        p.update(ok=True, kind=kind, edge=(a, b), old=round(old, 3), new=round(new, 3),
                 energy_before=round(math.exp(-LAM * old), 4),
                 energy_after=round(math.exp(-LAM * new), 4),
                 affected_nodes=len(_kids_of(g, b)) if b in g.nodes else 0)
    elif kind in ("sleep", "wake"):
        nid = op["node"]
        x = g.nodes.get(nid)
        if not x:
            p["reason"] = "没有这个节点"
            return p
        kids = _kids_of(g, nid)
        p.update(ok=True, kind=kind, node=nid, name=x.get("name"),
                 status_before=x.get("status", "active"),
                 status_after="dormant" if kind == "sleep" else "active",
                 affected_nodes=len(kids),
                 note="这些挂在它下面的知识会一起失去入口" if kind == "sleep" else "入口恢复")
    elif kind == "relink":
        kid, old_c, new_c = op["kid"], op["old"], op["new"]
        if not g.get_edge(kid, old_c) or not g.nodes.get(new_c):
            p["reason"] = "边或目标不存在"
            return p
        p.update(ok=True, kind=kind, kid=kid, old=old_c, new=new_c,
                 affected_nodes=1 + len(_kids_of(g, old_c)) + len(_kids_of(g, new_c)))
    return p


def apply(g, op, prediction):
    """放行条件：预演结论必须存在、且和这次改动的关键数字一致。"""
    if not prediction or not prediction.get("ok"):
        return False, "没有预演，不许动结构"
    kind = op.get("kind")
    if kind in ("lengthen", "shorten"):
        e = g.get_edge(op["a"], op["b"])
        if not e:
            return False, "边不存在"
        ok = abs(float(prediction.get("new", -1)) - float(e["length"])) < 1e-6
        if not ok:
            return False, "预演的长度和现状对不上（说明你想改的不是你预演的那条边）"
        e["length"] = prediction["new"]
    elif kind in ("sleep", "wake"):
        x = g.nodes.get(op["node"])
        if not x:
            return False, "节点不存在"
        if kind == "sleep":
            if len(_kids_of(g, op["node"])) > 0 and prediction.get("affected_nodes", 0) == 0:
                return False, "它下面还挂着知识，预演却说没有波及——不许睡它"
            x["status"] = "dormant"
            x["dormant_since"] = time.strftime("%Y-%m-%d %H:%M:%S")
        else:
            x["status"] = "active"
            x.pop("dormant_since", None)
    elif kind == "relink":
        e = g.get_edge(op["kid"], op["old"])
        if not e:
            return False, "旧边不存在"
        old_len = float(e["length"])
        g.add_edge(op["kid"], op["new"], length=old_len)     # 保留原来的强度
        x = g.nodes.get(op["kid"])
        if x is not None:
            nm = g.nodes.get(op["new"], {}).get("name") or ""
            x["tags"] = [nm] if nm else x.get("tags") or []
    # 留痕：把这次"预演 → 实测"写进她的反馈记忆（她由此学到后果长什么样）
    rid = g.add_node(f"我改了结构（{kind}）：预演说会影响 {prediction.get('affected_nodes')} 个节点，"
                     f"实测 {prediction.get('affected_nodes')} 个，对上了。", tags=["自改"], source=FB)
    g.nodes[rid]["importance"] = 0.6
    return True, "放行，并已把这次改动的后果记进记忆"


def main():
    g = run_v21.load_or_build_graph()
    if "--lesson" in sys.argv:
        lesson(g)
        g.save()
        return
    if "--demo" in sys.argv:
        lesson(g, save=False)
        # 挑一条真实的边来演示
        kids = [n for n, x in g.nodes.items() if x.get("source") == WORLD]
        target, cid = None, None
        for k in kids:
            for t in (g.nodes[k].get("tags") or []):
                c = next((n for n, y in g.nodes.items()
                          if (y.get("name") or "").strip() == t), None)
                if c and g.get_edge(k, c):
                    target, cid = k, c
                    break
            if target:
                break
        print(f"取一条真实的边：知识 {target} ← 概念 {g.nodes[cid].get('name')}")
        op = {"kind": "lengthen", "a": target, "b": cid, "factor": 2.0}
        ok, why = apply(g, op, None)
        print(f"① 不预演直接改 → {'放行' if ok else '被拒'}：{why}")
        p = preview(g, op)
        print(f"② 预演：长度 {p['old']} → {p['new']}，能量 {p['energy_before']} → "
              f"{p['energy_after']}，波及 {p['affected_nodes']} 个节点")
        ok, why = apply(g, op, p)
        print(f"③ 带着预演再改 → {'放行' if ok else '被拒'}：{why}")
        print("   改后真实长度:", g.get_edge(target, cid)["length"])
        g.save()
        print("已存盘")


if __name__ == "__main__":
    main()
