# -*- coding: utf-8 -*-
"""
自适应机制 · 对话输出模块（1.2 新增第⑧阶段）
================================================
输入是对话，输出也应该是对话：给定一轮用户输入，
  - 注意力把输入当 query，检索/激活最相关的记忆节点
  - 遗忘状态过滤：休眠(dormant)的记忆节点"想不起来"，不进回复
  - 规则模板把激活记忆组装成自然语言回复（不接外部 LLM，纯本地可复现）
  - 依据列表落盘 demo_response.json，方便看"这句话是凭哪些记忆说的"

可扩展点：把 _compose 换成 LLM 调用即可升级为"记忆增强生成"。
"""
import json
import os

import config


def _friendly(name):
    """节点名转口语：'画图+绘画' -> '画图、绘画'；去掉 抽象:/簇: 前缀；簇名过长只取前两段"""
    s = name
    for pre in ("抽象:", "簇：", "簇:", "抽象："):
        if s.startswith(pre):
            s = s[len(pre):]
    parts = [p for p in s.split("/") if p.strip()]
    if len(parts) > 2:
        s = "/".join(parts[:2])
    s = s.replace("+", "、")
    s = s.replace("/", "、")
    return s.strip("、 ")


class DialogResponder:
    """对话输出器：输入(text, tags) -> (回复文本, 记忆依据列表)"""

    def __init__(self, path="demo_cluster.json", threshold=config.ATTN_THRESHOLD,
                 min_rel=config.RESPOND_MIN_REL):
        from attention import AttentionSpreading
        self.path = path
        self.threshold = threshold
        self.min_rel = min_rel
        self.at = AttentionSpreading(path, threshold=threshold)
        self.nodes = self.at.nodes

    # ---------- 记忆检索 ----------
    def _pick_start(self, tags):
        """挑一个与输入标签最相关的 active 节点当点火点；全休眠则返回 None"""
        best, best_score = None, -1
        for nid, n in self.nodes.items():
            if n.get("status") == "dormant":
                continue
            s = sum(1 for t in (tags or []) if t in "".join(n.get("tags", [])))
            if s > best_score:
                best, best_score = nid, s
        return best

    def recall(self, text, tags=None, query=None, min_rel=None):
        """检索激活记忆 -> [(node_id, energy, node, relevance)] 按能量降序"""
        min_rel = self.min_rel if min_rel is None else min_rel
        start = self._pick_start(tags)
        if start is None:
            return []
        q = query or (tags[0] if tags else text)
        act, _hist, attn, _swapped = self.at.fire(
            start, query=q, min_rel=0.0, soft=True)
        recalled = []
        for nid, e in sorted(act.items(), key=lambda x: -x[1]):
            n = self.nodes[nid]
            if n.get("status") == "dormant":
                continue  # 遗忘：休眠节点想不起来
            rel = attn.get(nid, 0.0)
            if rel < min_rel:
                continue  # 相关性太低不算有效记忆
            recalled.append((nid, e, n, rel))
        return recalled

    # ---------- 对话组装 ----------
    def _compose(self, text, recalled, tags=None):
        if not recalled:
            return f"「{text}」这个我好像还没听你聊过诶，多跟我说说？"
        leaves = [r for r in recalled if r[2]["type"] == "leaf"]
        clusters = [r for r in recalled if r[2]["type"] == "cluster"]
        abstracts = [r for r in recalled if r[2]["type"] == "abstract"]

        if abstracts:
            a = abstracts[0][2]
            return (f"说到「{text}」，我记得你之前对{_friendly(a['name'])}"
                    f"这些都很上心，我把它们串成了一条主线记着呢。")
        if clusters:
            c = clusters[0][2]
            # 点名与本次输入直接相关的激活叶子，让回复落到具体记忆上
            hits = []
            for l in leaves:
                nm = l[2]["name"]
                if tags and any(t in nm for t in tags):
                    hits.append(_friendly(nm))
            extra = ("，还有 " + "、".join(hits[:2])) if hits else ""
            return (f"嗯，「{text}」啊——你以前聊过一整个话题堆，"
                    f"像{_friendly(c['name'])}{extra}这些，我都归到一块儿了，一提就想起来。")
        if leaves:
            l0 = leaves[0][2]
            base = f"我记得你之前提过{_friendly(l0['name'])}，这次又说到「{text}」，是又有新想法啦？"
            if len(leaves) > 1:
                extra = _friendly(leaves[1][2]["name"])
                base += f" 对了，你之前还聊过{extra}。"
            return base
        return f"「{text}」这事我有点印象，但具体记不太清了。"

    def respond(self, text, tags=None):
        recalled = self.recall(text, tags)
        return self._compose(text, recalled, tags), recalled

    def to_records(self, turns):
        """把多轮对话整理成落盘记录"""
        out = []
        for text, tags in turns:
            reply, ev = self.respond(text, tags)
            out.append({
                "input": text,
                "tags": tags or [],
                "reply": reply,
                "evidence": [
                    {"id": nid, "name": n["name"], "type": n["type"],
                     "energy": e, "relevance": rel, "status": n.get("status", "active")}
                    for nid, e, n, rel in ev
                ],
            })
        return out


def demo():
    """演示：正常记忆 vs 快进60天后（遗忘），同一个问题输出不同"""
    from datetime import datetime
    from forget import ForgettingCurve
    import shutil

    turns = [
        ("今天突然想画画了", ["画图", "绘画"]),
        ("你还记得我喜欢看直播吗", ["直播"]),
    ]
    rd = DialogResponder("demo_cluster.json")
    records = rd.to_records(turns)
    print("[⑧ 对话输出] 正常记忆：")
    for r in records:
        print(f"  输入: {r['input']}")
        print(f"  回复: {r['reply']}")
        evs = " / ".join(f"{e['name'][:16]}({e['type']},{e['energy']})" for e in r["evidence"][:3])
        print(f"  依据: {evs or '无'}")

    # 快进 60 天：遗忘后的同一个问题
    tmp = "demo_forget_respond.json"
    shutil.copy("demo_cluster.json", tmp)
    fc = ForgettingCurve(tmp, half_life_days=30.0)
    fc.simulate_days(60)
    rd_f = DialogResponder(tmp)
    reply_f, ev_f = rd_f.respond("你还记得我喜欢看直播吗", ["直播"])
    os.remove(tmp)
    records.append({
        "input": "你还记得我喜欢看直播吗（快进60天后）",
        "tags": ["直播"],
        "reply": reply_f,
        "evidence": [
            {"id": nid, "name": n["name"], "type": n["type"],
             "energy": e, "relevance": rel, "status": n.get("status", "active")}
            for nid, e, n, rel in ev_f
        ],
    })
    print("  [快进60天后] 同一问题：")
    print(f"  输入: 你还记得我喜欢看直播吗")
    print(f"  回复: {reply_f}")

    with open("demo_response.json", "w", encoding="utf-8") as f:
        json.dump({
            "meta": {
                "version": "0.1.0",
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "turn_count": len(records),
                "note": "对话输出：输入对话 -> 注意力检索记忆 -> 规则组装回复",
            },
            "turns": records,
        }, f, ensure_ascii=False, indent=2)
    print(f"[⑧ 对话输出] 已生成 demo_response.json ({len(records)} 轮)")
    return records


if __name__ == "__main__":
    demo()
