# -*- coding: utf-8 -*-
"""
对话窗口服务器 (1.3) —— 接用户自写 UI
=====================================
挂载桌面 ui.zip 解压出来的 ui/index.html（对话窗口 1.3），实现其全部接口：

    GET  /                          -> ui/index.html
    GET  /assets/ui/<file>          -> ui/ 下图片等静态资源
    POST /api/chat                  {text, tags, learn} -> {reply, evidence, learned}
    GET  /api/persona               -> 人格设定
    POST /api/persona               -> 保存人格设定
    GET  /api/memories?q=           -> 记忆区列表（真实记忆图）
    GET  /api/memories/stats        -> 记忆统计
    POST /api/memories              {text, tags} -> 新增记忆（写入图）
    POST /api/memories/delete       {index} -> 删除记忆
    GET  /api/knowledge?q=          -> 知识库列表
    GET  /api/knowledge/stats       -> 知识库统计
    POST /api/knowledge             {text, tags} -> 新增知识
    POST /api/knowledge/delete      {index} -> 删除知识
    GET  /api/logs?since=N          -> 运行日志（增量）

聊天链路：真实记忆图 feed -> 情绪读数 -> 话系统开口；带 #标签 + learn 会写入记忆图。

启动：
    python server.py [--port 8765]
"""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime

import config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

from flask import Flask, jsonify, request, send_from_directory

import mood
import talk
import selfsense
import reception
import dialogue
from relay_cognition import RelayCognition
from run_v21 import (graph_to_mood_view, load_or_build_graph,
                     seed_first_order, pick_talk_pool)
from skill_box import export_skill_box, peek_skill_box, import_skill_box

app = Flask(__name__)
app.json.ensure_ascii = False

UI_DIR = os.path.join(HERE, "ui")
BOX_DIR = os.path.join(HERE, "boxes")
PERSONA_FILE = os.path.join(HERE, "persona.json")
KNOWLEDGE_FILE = os.path.join(HERE, "knowledge.json")

g = None
_last_curious = set()
_prev_turn = None     # 上一轮她开口的事件（接住机制：这句要接着它判"接没接上"）
_DLG = dialogue.Track()   # 对话状态：焦点（指代用）+ 欠着的提问
_logs = []            # 运行日志（内存环形）
LOG_MAX = 500


# ---------------------------------------------------------------- 日志
def add_log(msg, level="info"):
    _logs.append({"t": datetime.now().strftime("%H:%M:%S"), "msg": msg, "level": level})
    if len(_logs) > LOG_MAX:
        del _logs[:len(_logs) - LOG_MAX]


# ---------------------------------------------------------------- 人格
DEFAULT_PERSONA = {"name": "露露", "tone": "活泼", "about": "",
                   "style": "", "calling": "大哥哥"}


def load_persona():
    if os.path.exists(PERSONA_FILE):
        try:
            with open(PERSONA_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return dict(DEFAULT_PERSONA)


def save_persona(p):
    with open(PERSONA_FILE, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 知识库
def load_kb():
    if os.path.exists(KNOWLEDGE_FILE):
        try:
            with open(KNOWLEDGE_FILE, encoding="utf-8") as f:
                return json.load(f).get("items", [])
        except Exception:
            pass
    return []


def save_kb(items):
    with open(KNOWLEDGE_FILE, "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 记忆图
def memories_items(q=""):
    """记忆区 = 真实记忆图的节点（leaf=你的事）"""
    items = []
    for nid, n in g.nodes.items():
        name = n.get("name") or n.get("title") or nid
        tags = n.get("tags") or []
        ntype = n.get("type", "leaf")
        if ntype == "cluster":
            continue          # 簇是组织者，不放进"你的事"
        if q and q not in name and not any(q in t for t in tags):
            continue
        items.append({"index": nid, "text": name, "tags": tags,
                      "cat": "对话" if n.get("source") == "对话" else "记忆"})
    return items


def add_memory(text, tags):
    """新记忆写入图：先查重（feed 可能已把这句话长成节点），复用则合并标签"""
    nid = None
    for nid2, n in g.nodes.items():
        if (n.get("name") or n.get("title") or nid2) == text:
            nid = nid2
            n["tags"] = sorted(set((n.get("tags") or []) + tags))
            break
    if nid is None:
        nid = g.add_node(text, tags=tags, source="对话")
    # 找标签匹配的簇，连一条短边（默认新节点挂到相关簇）
    best, best_len = None, 1.0
    for n2id, n2 in g.nodes.items():
        if n2.get("type") != "cluster":
            continue
        t2 = set(n2.get("tags") or [])
        hit = len(t2 & set(tags))
        if hit and hit > best_len:
            best, best_len = n2id, hit
    if best:
        if g.get_edge(nid, best) is None:
            g.add_edge(nid, best, length=0.45)
    g.save()
    add_log(f"新记忆已写入图：{text}（tags={tags}）", "learn")
    return nid


# ---------------------------------------------------------------- 聊天
def chat_reply(text, tags, learn):
    """真实记忆图 feed -> 情绪 -> 话系统开口，返回 (reply, evidence, learned)"""
    global _last_curious, _prev_turn
    # ---- 对话状态（dialogue.py）：先补指代，再决定这一轮按什么意图回 ----
    # 补过指代的句子喂进图（"它"→"吉他"，激活才对得上），原文仍按原样记进记忆。
    if _DLG.tokenize is None:
        _DLG.tokenize = g.eye.tokenizer   # 指代候选要用她自己的分词器
    fed, intent_src, note = _DLG.hear(text)
    if note:
        add_log(f"指代：{note[0]} → {note[1]}", "info")
    if intent_src != fed:
        add_log(f"还欠着一个问题：{intent_src}（这轮先按它来回）", "info")
    reply, act, log, pool = g.feed(fed, grow=False)   # 只读：不隐式生长记忆
    act = g.enrich(fed, act)                           # 子词补激活（引擎内）
    # ---- 接住（reception.py）：这句落在她上一句的哪儿 ----
    # 放在 feed 之后、落盘之前：直接复用 feed 算出来的激活（g.last_energy），不重算一遍；
    # 只读判断 + 缩边，然后由下面这次 save 一起落盘。她自己的话绝不再喂回去（不自激）。
    if _prev_turn and getattr(config, "RECEPTION_ENABLED", True):
        try:
            rc = reception.reinforce(g, _prev_turn, fed, write=True,
                                     energy=g.last_energy, pool=g.last_pool)
            if rc.get("changed"):
                add_log(f"她自己看出接上了（{rc['hit']:.2f}）：{len(rc['changed'])} 条边变短", "learn")
        except Exception as exc:                       # noqa: BLE001
            add_log(f"接住判断跳过：{type(exc).__name__}: {exc}", "warn")
    g.save()

    # ---- 自感：眼睛看见、神经被点着（身体体验流）----
    selfsense.record("eye", text)
    if act:
        selfsense.record("nerve", text, f"点着{len(act)}个节点")

    nodes, adj = graph_to_mood_view(g)
    if act:
        seeds = sorted(act, key=lambda k: -act[k])[:5]
    else:
        seeds = mood.pick_seeds(nodes, 5)
    m = mood.read_mood(nodes, adj, seeds, threshold=0.25, rounds=6)

    # ---- 自感：心跳一下（情绪读数就是她的生理反应）----
    selfsense.record("heart", f"唤醒{m['arousal']:.2f} 好奇{m['curiosity']}",
                     "顺畅" if m["fluency"] >= 0.5 else "卡顿")

    # evidence：这轮被点亮的记忆（给 UI 的"记忆依据"，跳过回声节点）
    # 顺序和话头一致（先认字再联想）：纯按激活能量排会把她"认得这句"的记忆埋在 27k 里
    evidence = []
    if act or pool:
        for nid in seed_first_order(pool, act)[:24]:
            if nid not in act:
                continue
            energy = act[nid]
            if g.is_echo(nid):
                continue
            n = g.nodes.get(nid, {})
            name = n.get("name") or n.get("title") or nid
            evidence.append({"name": name, "type": n.get("type", "leaf"),
                             "energy": round(energy, 2), "relevance": round(energy, 2)})
            if len(evidence) >= 6:
                break
    else:
        # feed 没点亮任何节点：用情绪挑的种子补证据，别让 UI 空着
        for nid in seeds[:4]:
            n = g.nodes.get(nid, {})
            name = n.get("name") or n.get("title") or nid
            evidence.append({"name": name, "type": n.get("type", "leaf"),
                             "energy": 0.0, "relevance": 0.0})

    # 话系统：她想不想开口（取材池和主线同一个定义：先认字再联想，跳过回声）
    # 注意：这两个名字必须在**模块顶部**导入。之前写在这一行，Python 把 seed_first_order
    # 当成整个函数的局部变量，上面 evidence 那段先用就 UnboundLocalError → /api/chat 500。
    if act or pool:
        talk_pool = pick_talk_pool(seed_first_order(pool, act), nodes, g, seed_ids=set(pool))
    else:
        talk_pool = pick_talk_pool(seeds[:5], nodes, g, n=5)
    # ---- 自省（v0.3）：熟练了就不每轮读自己——只在情绪大波动或没话可说时
    #      才把"我自己"放进话里（她靠身体感找到话头）----
    if m["arousal"] >= 0.55 or m["curiosity"] >= 8 or len(talk_pool) < 2:
        talk_pool.append(("__self__", selfsense.self_name()))
    ev = talk.maybe_talk(m, talk_pool, stimulus=intent_src)
    _prev_turn = dict(ev, _at=time.time()) if ev else None   # 下一句用它判接住（带时间戳）
    _DLG.replied((ev or {}).get("said", ""))                 # 欠着的提问答上了就销账
    _focus = seed_first_order(pool, act)[:3]
    _DLG.set_focus([(nid, (g.nodes.get(nid) or {}).get("name") or nid) for nid in _focus])

    if ev:
        reply = ev["said"]
        add_log(f"她开口了（冲动 {ev['impulse']:.2f}）：{ev['said']}", "ok")
        # ---- 自感：嘴开合了一下 ----
        selfsense.record("mouth", ev["said"])
    elif evidence:
        names = [e["name"] for e in evidence[:3]]
        reply = "嗯……我记得" + "、".join("「%s」" % n for n in names) + "，这些我还记得。"
        add_log("这轮情绪没到说话线，回了一句稳妥话", "info")
    else:
        reply = "这个我好像还没听过……你多说说，我会记住的。"
        add_log("没点亮任何记忆，回复了存疑话", "warn")

    # 好奇清单（增量）
    if m["curiosity"] >= 3:
        fresh = [nodes[nid].get("name") or nodes[nid].get("title") or nid
                 for nid in m["fresh_nodes"]]
        fresh = [nm for nm in fresh if nm not in _last_curious][:3]
        if fresh:
            _last_curious |= set(fresh)
            with open(config.CURIOUS_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(fresh) + "\n")
            add_log("她好奇了：" + "、".join(fresh), "curious")

    # 学习：带标签 + learn -> 写入真实记忆图
    learned = False
    if learn and tags:
        add_memory(text, tags)
        learned = True

    with open(mood.MOOD_LOG, "a", encoding="utf-8") as f:
        f.write(f"[对话] arousal={m['arousal']} fluency={m['fluency']} "
                f"curiosity={m['curiosity']} activated={m['activated']}/{m['total']}\n")
    return reply, evidence, learned


# ---------------------------------------------------------------- 路由
@app.get("/")
def index():
    return send_from_directory(UI_DIR, "index.html")


@app.get("/assets/ui/<path:fname>")
def ui_asset(fname):
    return send_from_directory(UI_DIR, fname)


@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    tags = [t for t in (data.get("tags") or []) if str(t).strip()]
    learn = bool(data.get("learn"))
    if not text:
        return jsonify({"error": "说的话不能为空"}), 400
    try:
        reply, evidence, learned = chat_reply(text, tags, learn)
        return jsonify({"reply": reply, "evidence": evidence, "learned": learned})
    except Exception as exc:
        add_log(f"/api/chat 出错：{exc}", "err")
        return jsonify({"error": str(exc)}), 500


@app.get("/api/persona")
def api_persona_get():
    return jsonify(load_persona())


@app.post("/api/persona")
def api_persona_post():
    data = request.get_json(silent=True) or {}
    p = load_persona()
    for k in ("name", "tone", "about", "style", "calling"):
        if k in data:
            p[k] = str(data[k]).strip()
    save_persona(p)
    add_log(f"人格已保存：{p.get('name')} / {p.get('tone')}", "info")
    return jsonify(p)


@app.get("/api/memories")
def api_memories():
    q = (request.args.get("q") or "").strip()
    return jsonify({"items": memories_items(q)})


@app.get("/api/memories/stats")
def api_memories_stats():
    items = memories_items()
    cats, tag_counter = {}, {}
    for it in items:
        cats[it["cat"]] = cats.get(it["cat"], 0) + 1
        for t in it["tags"]:
            tag_counter[t] = tag_counter.get(t, 0) + 1
    top = sorted(tag_counter.items(), key=lambda kv: -kv[1])[:6]
    return jsonify({"total": len(items), "cats": cats, "top_tags": top})


@app.post("/api/memories")
def api_memories_add():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    tags = [t for t in (data.get("tags") or []) if str(t).strip()]
    if not text:
        return jsonify({"error": "内容不能为空"}), 400
    try:
        add_memory(text, tags)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.post("/api/memories/delete")
def api_memories_delete():
    data = request.get_json(silent=True) or {}
    nid = data.get("index") or ""
    if nid in g.nodes:
        g.delete_node(nid)
        g.save()
        add_log(f"删除了记忆节点：{nid}", "info")
        return jsonify({"ok": True})
    return jsonify({"error": "没找到这条记忆"}), 404


@app.get("/api/knowledge")
def api_knowledge():
    q = (request.args.get("q") or "").strip()
    items = []
    for i, it in enumerate(load_kb()):
        if q and q not in it.get("text", "") and not any(q in t for t in it.get("tags", [])):
            continue
        items.append({"index": i, "text": it.get("text", ""),
                      "tags": it.get("tags", []), "cat": "知识"})
    return jsonify({"items": items})


@app.get("/api/knowledge/stats")
def api_knowledge_stats():
    items = load_kb()
    cats, tag_counter = {"知识": len(items)}, {}
    for it in items:
        for t in it.get("tags", []):
            tag_counter[t] = tag_counter.get(t, 0) + 1
    top = sorted(tag_counter.items(), key=lambda kv: -kv[1])[:6]
    return jsonify({"total": len(items), "cats": cats, "top_tags": top})


@app.post("/api/knowledge")
def api_knowledge_add():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    tags = [t for t in (data.get("tags") or []) if str(t).strip()]
    if not text:
        return jsonify({"error": "内容不能为空"}), 400
    items = load_kb()
    items.append({"text": text, "tags": tags})
    save_kb(items)
    add_log(f"知识库新增：{text}", "learn")
    return jsonify({"ok": True})


@app.post("/api/knowledge/delete")
def api_knowledge_delete():
    data = request.get_json(silent=True) or {}
    idx = data.get("index")
    if isinstance(idx, int) and 0 <= idx < len(load_kb()):
        items = load_kb()
        items.pop(idx)
        save_kb(items)
        add_log(f"知识库删除 #{idx}", "info")
        return jsonify({"ok": True})
    return jsonify({"error": "没找到这条知识"}), 404


# ---------------------------------------------------------------- 技能盒子
def _box_files():
    if not os.path.isdir(BOX_DIR):
        return []
    return sorted([f for f in os.listdir(BOX_DIR) if f.endswith(".json")], reverse=True)


@app.get("/api/skills")
def api_skills_list():
    items = []
    for f in _box_files():
        try:
            info = peek_skill_box(os.path.join(BOX_DIR, f))
            info["file"] = f
            items.append(info)
        except Exception as e:
            items.append({"file": f, "error": str(e)})
    return jsonify({"items": items})


@app.post("/api/skills/export")
def api_skills_export():
    data = request.get_json(silent=True) or {}
    try:
        seeds = [s.strip() for s in str(data.get("seeds") or "").replace("，", ",").split(",") if s.strip()]
        title = (data.get("title") or "").strip()
        desc = (data.get("desc") or "").strip()
        hops = int(data.get("hops") or 2)
        if not seeds:
            return jsonify({"error": "至少填一个技能关键词（用逗号分隔）"}), 400
        os.makedirs(BOX_DIR, exist_ok=True)
        fname = (title or "技能盒子") + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"
        path = os.path.join(BOX_DIR, fname)
        rep = export_skill_box(g, seeds, path, title=title, desc=desc, hops=hops)
        rep["file"] = fname
        add_log(f"技能已封存：{rep['title']}（{rep['nodes']}节点/{rep['edges']}边）", "learn")
        return jsonify(rep)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.post("/api/skills/import")
def api_skills_import():
    data = request.get_json(silent=True) or {}
    fname = (data.get("box") or "").strip()
    if not fname or "/" in fname or "\\" in fname or ".." in fname:
        return jsonify({"error": "盒子名不合法"}), 400
    path = os.path.join(BOX_DIR, fname)
    if not os.path.exists(path):
        return jsonify({"error": "盒子不存在"}), 404
    try:
        rep = import_skill_box(g, path)
        g.save()
        add_log(f"技能已嫁接：{rep['title']}（新建{rep['created']}，合并{rep['merged']}）", "learn")
        return jsonify(rep)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/logs")
def api_logs():
    since = int(request.args.get("since") or 0)
    return jsonify({"logs": _logs[since:], "total": len(_logs)})


# ---------------------------------------------------------------- 启动
def main():
    ap = argparse.ArgumentParser(description="对话窗口 1.3（接用户自写 UI）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    global g
    g = load_or_build_graph()      # v2.1：走统一入口，带眼睛（idf）与自适应中继门槛
    add_log(f"记忆图已加载：{len(g.nodes)} 节点 / {len(g.edges)} 边", "info")

    url = f"http://127.0.0.1:{args.port}"
    print("=" * 46)
    print("对话窗口 1.3 已启动:", url)
    print("界面：ui/index.html（用户自写）")
    print("按 Ctrl+C 停止")
    print("=" * 46)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
