# -*- coding: utf-8 -*-
"""
话系统 · 网页实验室 v0.1
========================
在浏览器里直接养她：喂刺激 -> 看她开口 -> 点「接住/冷场」-> 亲眼看她身上的边变化。

启动：
    python webui.py                # 端口 8766，自动开浏览器
    python webui.py --port 9000    # 自定义端口
    python webui.py --no-browser   # 不开浏览器，手动访问 http://127.0.0.1:8766

说明：
  * 复用 run_v21 完整链路（feed -> 情绪 -> 话系统），只是把打印换成网页
  * 网页版默认不自动调搜索眼，好奇心只更新好奇清单（避免页面卡顿）
"""
import argparse
import os
import sys
import threading
import time
import webbrowser

import config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

from flask import Flask, jsonify, request

import mood
import talk
import reception
import dialogue
from relay_cognition import RelayCognition
from run_v21 import (load_or_build_graph, graph_to_mood_view, seed_first_order,
                     pick_talk_pool)

app = Flask(__name__)
app.json.ensure_ascii = False

GRAPH = config.GRAPH_FILE
CURIOUS_FILE = config.CURIOUS_FILE

g = None
_last_curious = set()
_last_ev = None      # 最近一轮她开口的事件（等反馈，反馈后清空）
_prev_turn = None    # 上一轮她的话（接住机制用：这一句要接着它判"接没接上"，点过反馈也不清）
_DLG = dialogue.Track()   # 对话状态：焦点（指代用）+ 欠着的提问
_round_no = 0


# ---------------------------------------------------------------- 数据层
def graph_payload():
    """当前图 -> 前端可画的 json"""
    nodes = sorted(g.nodes.values(),
                   key=lambda n: (n.get("type", "") != "cluster", n["id"]))
    node_list = [{"id": n["id"],
                  "name": n.get("name") or n.get("title") or n["id"],
                  "type": n.get("type", "node")} for n in nodes]
    edge_list = [{"a": e["source_id"], "b": e["target_id"], "length": e["length"]}
                 for e in g.edges.values()]
    return {"node_count": len(node_list), "edge_count": len(edge_list),
            "nodes": node_list, "edges": edge_list}


def web_round(stimulus):
    """跑一轮，返回结构化结果（与 run_v21.run_round 同链路）"""
    global _round_no, _last_ev, _last_curious, _prev_turn
    _round_no += 1

    # 对话状态（dialogue.py）：补指代 + 决定这一轮按什么意图回
    if _DLG.tokenize is None:
        _DLG.tokenize = g.eye.tokenizer   # 指代候选要用她自己的分词器
    fed, intent_src, note = _DLG.hear(stimulus)
    if note:
        print(f"  [指代] {note[0]} → {note[1]}")
    reply, act, log, pool = g.feed(fed)

    # ---- 接住（reception.py）：这句落在她上一句的哪儿 ----
    # 放在 feed 之后、落盘之前：复用 feed 刚算出来的激活（g.last_energy），不重算一遍。
    rc = None
    if _prev_turn and getattr(config, "RECEPTION_ENABLED", True):
        try:
            rc = reception.reinforce(g, _prev_turn, fed, write=True,
                                     energy=g.last_energy, pool=g.last_pool)
            rc["text"] = reception.describe(g, rc)
            rc["core"] = [g.nodes.get(n, {}).get("name", n) for n in rc.get("core", [])]
            rc["echo"] = [g.nodes.get(n, {}).get("name", n) for n in rc.get("echo", [])]
            rc["changed_n"] = len(rc.get("changed") or [])
        except Exception as exc:                          # noqa: BLE001
            rc = {"ok": False, "reason": f"{type(exc).__name__}: {exc}", "text": "接住判断跳过"}
    g.save()

    nodes, adj = graph_to_mood_view(g)
    if act:
        seeds = sorted(act, key=lambda k: -act[k])[:5]
    else:
        seeds = mood.pick_seeds(nodes, 5)
    m = mood.read_mood(nodes, adj, seeds, threshold=0.25, rounds=6)
    tips = mood.modulate(m)

    fresh_names = []
    if m["curiosity"] >= 3:
        fresh_names = [nodes[nid].get("name") or nodes[nid].get("title") or nid
                       for nid in m["fresh_nodes"]]
        fresh_names = [nm for nm in fresh_names if nm not in _last_curious][:3]
        if fresh_names:
            _last_curious |= set(fresh_names)
            with open(CURIOUS_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(fresh_names) + "\n")

    if act or pool:
        # 话头：先认字（响应池）再联想（激活），只按激活能量排会被饱和的大枢纽霸榜
        talk_pool = pick_talk_pool(seed_first_order(pool, act), nodes, g, seed_ids=set(pool))
    else:
        talk_pool = pick_talk_pool(seeds[:5], nodes, g, n=5)
    ev = talk.maybe_talk(m, talk_pool, stimulus=intent_src)
    _last_ev = ev   # 记住这轮的话（可能是 None），等她反馈
    _prev_turn = dict(ev, _at=time.time()) if ev else None   # 下一句用它判接住（带时间戳）
    _DLG.replied((ev or {}).get("said", ""))                 # 欠着的提问答上了就销账
    _focus = seed_first_order(pool, act)[:3]
    _DLG.set_focus([(nid, (g.nodes.get(nid) or {}).get("name") or nid) for nid in _focus])

    with open(mood.MOOD_LOG, "a", encoding="utf-8") as f:
        f.write(f"[网页轮{_round_no}] arousal={m['arousal']} fluency={m['fluency']} "
                f"curiosity={m['curiosity']} activated={m['activated']}/{m['total']}\n")

    return {
        "round": _round_no,
        "stimulus": stimulus,
        "mood": {"arousal": round(m["arousal"], 3),
                 "fluency": round(m["fluency"], 3),
                 "curiosity": m["curiosity"],
                 "activated": m["activated"], "total": m["total"]},
        "events": g.events[-5:],
        "tips": tips,
        "curious": fresh_names,
        "talk": ev,
        "reception": rc,
    }


# ---------------------------------------------------------------- 路由
@app.get("/")
def index():
    return PAGE


@app.get("/api/graph")
def api_graph():
    return jsonify(graph_payload())


@app.post("/api/round")
def api_round():
    data = request.get_json(silent=True) or {}
    stim = (data.get("stimulus") or "").strip()
    if not stim:
        return jsonify({"error": "刺激不能为空"}), 400
    try:
        result = web_round(stim)
    except Exception as exc:
        return jsonify({"error": f"这轮出错了：{exc}"}), 500
    result["graph"] = graph_payload()
    return jsonify(result)


@app.post("/api/react")
def api_react():
    global _last_ev
    data = request.get_json(silent=True) or {}
    reaction = (data.get("reaction") or "").strip()
    if _last_ev is None:
        return jsonify({"error": "她最近没开口，没有可反馈的话",
                        "changed": [], "graph": graph_payload()})
    changed_raw = talk.learn(_last_ev, g, reaction)
    g.save()
    changed = []
    if changed_raw:
        for a, b, old, new, actn in changed_raw:
            na = g.nodes.get(a, {}).get("name", a)
            nb = g.nodes.get(b, {}).get("name", b)
            changed.append({"a": na, "b": nb, "old": old, "new": new, "action": actn})
    said = _last_ev.get("said", "")
    _last_ev = None
    return jsonify({"said": said, "reaction": reaction,
                    "changed": changed, "graph": graph_payload()})


# ---------------------------------------------------------------- 前端
PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>话 · 实验室</title>
<style>
:root{
  --bg:#0b1020; --panel:#141b2e; --line:#22304d;
  --txt:#e6ecf7; --dim:#8b98b8; --acc:#f59e0b; --ok:#34d399; --bad:#f87171; --blue:#3b82f6;
}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:"Microsoft YaHei",system-ui,sans-serif;background:var(--bg);color:var(--txt);
     height:100vh;display:flex;flex-direction:column;overflow:hidden}
header{display:flex;align-items:center;gap:12px;padding:10px 18px;background:var(--panel);
       border-bottom:1px solid var(--line);flex:none}
.logo{width:13px;height:13px;border-radius:50%;background:var(--acc);box-shadow:0 0 12px var(--acc);
      animation:pulse 2.4s infinite}
@keyframes pulse{50%{opacity:.5}}
header h1{font-size:15px;letter-spacing:1px}
header .sub{font-size:11px;color:var(--dim)}
.badge{margin-left:auto;font-size:12px;color:var(--dim);display:flex;gap:16px}
.badge b{color:var(--txt)}
main{flex:1;display:grid;grid-template-columns:1fr 430px;min-height:0}
#chat{display:flex;flex-direction:column;min-width:0}
#msgs{flex:1;overflow-y:auto;padding:16px 18px;display:flex;flex-direction:column;gap:10px}
.msg{max-width:82%;padding:9px 13px;border-radius:13px;font-size:14px;line-height:1.65;
     word-break:break-word;white-space:pre-wrap}
.stim{align-self:flex-end;background:var(--blue);border-bottom-right-radius:3px}
.her{align-self:flex-start;background:var(--panel);border:1px solid var(--line);
     border-bottom-left-radius:3px}
.her .imp{font-size:11px;color:var(--acc);margin-bottom:3px}
.her .used{font-size:11px;color:var(--dim);margin-top:4px;border-top:1px dashed var(--line);padding-top:3px}
.mood,.hint,.event{align-self:center;color:var(--dim);font-size:12px;padding:3px 10px;
     border:1px dashed var(--line);border-radius:9px;max-width:94%;text-align:center}
.mood b{color:var(--txt)}
.hint{color:var(--dim)}
.learn{align-self:flex-start;background:rgba(52,211,153,.07);border:1px solid rgba(52,211,153,.35);
       color:var(--ok);font-size:12.5px;border-radius:10px}
.learn b{color:#a7f3d0}
.reactrow{align-self:flex-start;display:flex;gap:8px}
.reactrow button{padding:6px 16px;border-radius:999px;border:1px solid var(--line);
       background:var(--panel);color:var(--txt);font-size:13px;cursor:pointer;transition:.15s}
.reactrow button.ok:hover{border-color:var(--ok);color:var(--ok);background:rgba(52,211,153,.08)}
.reactrow button.bad:hover{border-color:var(--bad);color:var(--bad);background:rgba(248,113,113,.08)}
#inputbar{display:flex;gap:8px;padding:12px 16px;border-top:1px solid var(--line);background:var(--panel);flex:none}
#inputbar input{flex:1;padding:11px 14px;border-radius:12px;border:1px solid var(--line);
       background:#0d1526;color:var(--txt);font-size:14px;outline:none}
#inputbar input:focus{border-color:var(--acc)}
#inputbar button{padding:0 24px;border:none;border-radius:12px;background:var(--acc);color:#1a1205;
       font-weight:700;font-size:14px;cursor:pointer}
#viz{border-left:1px solid var(--line);display:flex;flex-direction:column;min-width:0}
#viz h2{font-size:12px;color:var(--dim);padding:10px 14px;border-bottom:1px solid var(--line);flex:none}
#viz h2 b{color:var(--txt)}
#svgwrap{flex:1;overflow:hidden;position:relative}
#graph{width:100%;height:100%;display:block}
.edge{stroke:#334155;stroke-width:1;transition:stroke .5s,stroke-width .5s}
.edge.flash{stroke:#fbbf24;animation:flash 1.1s ease-in-out 4}
@keyframes flash{50%{stroke:#fff;stroke-width:7}}
.node text{fill:#c9d6f2;font-size:11px;text-anchor:middle;pointer-events:none}
.node.cluster circle{fill:#f59e0b}
.node.cluster text{fill:#ffe1a8;font-weight:700}
.node.norm circle{fill:#1d2a44;stroke:#3b82f6;stroke-width:1.5}
.legend{position:absolute;left:10px;bottom:8px;font-size:10px;color:var(--dim);line-height:1.7}
.legend i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:-1px}
@media(max-width:900px){main{grid-template-columns:1fr} #viz{display:none}}
</style>
</head>
<body>
<header>
  <div class="logo"></div>
  <h1>话 · 实验室</h1>
  <span class="sub">喂刺激 · 看她开口 · 点反馈 · 看她身上的边变化</span>
  <div class="badge">
    <span>节点 <b id="bn">0</b></span>
    <span>边 <b id="be">0</b></span>
  </div>
</header>
<main>
  <section id="chat">
    <div id="msgs"></div>
    <div id="inputbar">
      <input id="stim" type="text" placeholder="喂她一个刺激，比如：直播 / 画图 / 烘焙 / 注意力……" autocomplete="off">
      <button onclick="sendStim()">喂</button>
    </div>
  </section>
  <aside id="viz">
    <h2>她身上的图 · <b id="vn">0</b> 节点 / <b id="ve">0</b> 边</h2>
    <div id="svgwrap">
      <svg id="graph" viewBox="0 0 640 480" preserveAspectRatio="xMidYMid meet"></svg>
      <div class="legend">
        <div><i style="background:#f59e0b"></i>簇</div>
        <div><i style="background:#1d2a44;border:1.5px solid #3b82f6"></i>记忆节点</div>
        <div style="color:#fbbf24">—— 闪烁 = 刚学会/变化</div>
      </div>
    </div>
  </aside>
</main>
<script>
const $ = s => document.querySelector(s);
const msgs = $("#msgs");
const W = 640, H = 480;
let nodePos = {};   // 节点位置缓存（力导向迭代的起点，避免每次跳动）

// ---------------- API ----------------
async function api(path, body){
  const r = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: {"Content-Type": "application/json"},
    body: body ? JSON.stringify(body) : undefined
  });
  return r.json();
}

// ---------------- 消息 ----------------
function addMsg(kind, html){
  const d = document.createElement("div");
  d.className = "msg " + kind;
  d.innerHTML = html;
  msgs.appendChild(d);
  msgs.scrollTop = msgs.scrollHeight;
  return d;
}
function clearReactRow(){
  const r = document.querySelector(".reactrow");
  if(r) r.remove();
}

// ---------------- 图 ----------------
function clusterSpot(name){
  if(name.includes("直播")) return {x:160, y:105};
  if(name.includes("画图")) return {x:160, y:370};
  if(name.includes("框架")) return {x:480, y:235};
  return {x:320, y:240};
}
function layout(nodes, edges){
  for(const n of nodes){
    if(!nodePos[n.id]){
      nodePos[n.id] = n.type === "cluster"
        ? clusterSpot(n.name)
        : {x: W/2 + (Math.random()*220-110), y: H/2 + (Math.random()*220-110)};
    }
  }
  for(let it=0; it<90; it++){
    const force = {};
    for(const n of nodes) force[n.id] = {x:0, y:0};
    for(let i=0;i<nodes.length;i++) for(let j=i+1;j<nodes.length;j++){
      const a=nodes[i], b=nodes[j];
      const pa=nodePos[a.id], pb=nodePos[b.id];
      let dx=pa.x-pb.x, dy=pa.y-pb.y, d=Math.hypot(dx,dy)||1;
      const f=9000/(d*d), ux=dx/d, uy=dy/d;
      force[a.id].x+=f*ux; force[a.id].y+=f*uy;
      force[b.id].x-=f*ux; force[b.id].y-=f*uy;
    }
    for(const e of edges){
      const pa=nodePos[e.a], pb=nodePos[e.b];
      if(!pa||!pb) continue;
      let dx=pb.x-pa.x, dy=pb.y-pa.y, d=Math.hypot(dx,dy)||1;
      const rest=28+e.length*195;
      const f=0.06*(d-rest), ux=dx/d, uy=dy/d;
      force[e.a].x+=f*ux; force[e.a].y+=f*uy;
      force[e.b].x-=f*ux; force[e.b].y-=f*uy;
    }
    for(const n of nodes){
      if(n.type==="cluster") continue;
      const p=nodePos[n.id];
      p.x=Math.max(28,Math.min(W-28,p.x+force[n.id].x));
      p.y=Math.max(28,Math.min(H-28,p.y+force[n.id].y));
    }
  }
}
function drawGraph(payload, flashNames){
  const {nodes, edges} = payload;
  $("#bn").textContent = payload.node_count;
  $("#be").textContent = payload.edge_count;
  $("#vn").textContent = payload.node_count;
  $("#ve").textContent = payload.edge_count;
  layout(nodes, edges);

  const ns = new Map(nodes.map(n => [n.id, n]));
  const flashPairs = new Set();
  if(flashNames){
    for(const nm of flashNames){
      const a = nodes.find(n => n.name === nm[0]);
      const b = nodes.find(n => n.name === nm[1]);
      if(a && b) flashPairs.add([a.id,b.id].sort().join("|"));
    }
  }

  const svg = $("#graph");
  svg.innerHTML = "";
  const NS = "http://www.w3.org/2000/svg";
  for(const e of edges){
    const key = [e.a,e.b].sort().join("|");
    const line = document.createElementNS(NS, "line");
    line.setAttribute("x1", nodePos[e.a].x); line.setAttribute("y1", nodePos[e.a].y);
    line.setAttribute("x2", nodePos[e.b].x); line.setAttribute("y2", nodePos[e.b].y);
    const w = Math.max(0.6, Math.min(5.5, 2.6/e.length));
    line.setAttribute("stroke-width", w);
    line.setAttribute("stroke", e.length <= 0.35 ? "#fbbf24" : e.length <= 0.6 ? "#64748b" : "#334155");
    line.setAttribute("stroke-opacity", e.length <= 0.35 ? .95 : .7);
    line.setAttribute("class", "edge" + (flashPairs.has(key) ? " flash" : ""));
    svg.appendChild(line);
  }
  for(const n of nodes){
    const p = nodePos[n.id];
    const grp = document.createElementNS(NS, "g");
    grp.setAttribute("class", "node " + (n.type === "cluster" ? "cluster" : "norm"));
    const c = document.createElementNS(NS, "circle");
    c.setAttribute("cx", p.x); c.setAttribute("cy", p.y);
    c.setAttribute("r", n.type === "cluster" ? 15 : 9);
    grp.appendChild(c);
    const t = document.createElementNS(NS, "text");
    t.setAttribute("x", p.x);
    t.setAttribute("y", p.y + (n.type === "cluster" ? 29 : 22));
    t.textContent = n.name.length > 12 ? n.name.slice(0,12)+"…" : n.name;
    grp.appendChild(t);
    svg.appendChild(grp);
  }
}

// ---------------- 轮次 ----------------
async function sendStim(){
  const input = $("#stim");
  const s = input.value.trim();
  if(!s) return;
  input.value = "";
  addMsg("stim", "🧪 刺激：<b>" + s.replace(/</g,"&lt;") + "</b>");
  clearReactRow();
  const d = await api("/api/round", {stimulus: s});
  if(d.error){ addMsg("hint", d.error); return; }
  renderRound(d);
}

function renderRound(d){
  const m = d.mood;
  addMsg("mood", "唤醒 <b>" + m.arousal + "</b> · 顺畅 <b>" + m.fluency + "</b> · 好奇 <b>" +
         m.curiosity + "</b> · 点亮 <b>" + m.activated + "/" + m.total + "</b> 个节点");
  if(d.reception && d.reception.ok)
    addMsg("hint", "🫧 她自己看接住：<b>" + d.reception.hit.toFixed(2) + "</b>｜" +
           (d.reception.core.length ? "你说的落在 " + d.reception.core.join("、") : "没落在她说的点上") +
           (d.reception.changed_n ? "｜" + d.reception.changed_n + " 条边变短了" : "｜这轮没边要动"));
  if(d.curious && d.curious.length)
    addMsg("hint", "🔍 她好奇了：" + d.curious.join("、") + "（已记入好奇清单）");
  if(d.talk){
    const used = (d.talk.used_ids || []).length;
    const el = addMsg("her",
      "<div class='imp'>冲动 " + d.talk.impulse.toFixed(2) + " —— 她开口了</div>" +
      "“" + d.talk.said.replace(/</g,"&lt;") + "”" +
      (used ? "<div class='used'>这句用了 " + used + " 个节点，等你的反应</div>" : ""));
    const row = document.createElement("div");
    row.className = "reactrow";
    row.innerHTML = "<button class='ok' onclick='react(\"接住\")'>👍 接住</button>" +
                    "<button class='bad' onclick='react(\"冷场\")'>👎 冷场</button>";
    msgs.appendChild(row);
    msgs.scrollTop = msgs.scrollHeight;
  } else {
    addMsg("hint", "冲动没过线，这轮她没开口（刺激再猛一点试试）");
  }
  drawGraph(d.graph);
}

async function react(r){
  clearReactRow();
  const d = await api("/api/react", {reaction: r});
  if(d.error){ addMsg("hint", d.error); return; }
  if(!d.changed || d.changed.length === 0){
    addMsg("hint", "你给了「" + r + "」，但她这句只用了一个词，没有组合可学");
    return;
  }
  const lines = d.changed.map(c => {
    if(c.action === "created")
      return "　<b>" + c.a + " ──" + c.new + "──▶ " + c.b + "</b>（新学会的组合）";
    return "　" + c.a + " <b>" + c.old + "→" + c.new + "</b> " + c.b;
  });
  const head = r === "接住" ? "💚 她接住了 —— 组合变强了" : "🧊 冷场 —— 组合变弱了";
  addMsg("learn", head + "：\n" + lines.join("\n"));
  drawGraph(d.graph, d.changed.map(c => [c.a, c.b]));
}

$("#stim").addEventListener("keydown", e => { if(e.key === "Enter") sendStim(); });

// 首屏：画当前图
api("/api/graph").then(d => {
  if(!d.error) drawGraph(d);
  addMsg("hint", "她醒了。喂个刺激，看她的情绪和话。<br>她开口后点「接住」或「冷场」，右边图里的边会当场变。");
});
</script>
</body>
</html>
"""


# ---------------------------------------------------------------- 启动
def main():
    ap = argparse.ArgumentParser(description="话系统 · 网页实验室")
    ap.add_argument("--port", type=int, default=8766, help="端口（默认 8766）")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    global g
    g = load_or_build_graph()

    url = f"http://127.0.0.1:{args.port}"
    print(f"话系统网页实验室已启动: {url}")
    print(f"记忆图: {GRAPH}（{len(g.nodes)} 节点 / {len(g.edges)} 边，继续积累）")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
