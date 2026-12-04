# -*- coding: utf-8 -*-
"""
生成桌面面板：重要节点框架面板.html
从 demo_cluster.json 内嵌数据，前端支持：
  - 聚类视图 / 分层视图 / 注意力演示（原有）
  - 注意力热力图：输入词 → 全图按 relevance 着色
  - 点火传播：点节点 → 沿注意力扩散，显示激活能量
  - 遗忘模式：dormant 节点半透明虚线、不参与传播
"""
import json
import os
import shutil

OUT_DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop", "重要节点框架面板.html")


def build_panel(src="demo_cluster.json", out_desktop=None, out_workspace="重要节点框架面板.html"):
    """从数据文件生成语义记忆面板 HTML。返回生成的文件路径列表。"""
    with open(src, "r", encoding="utf-8") as f:
        data = json.load(f)

    # edges 转三元组 [source, target, strength]，前端直接用
    nodes = data["nodes"]
    edges = [[e["source_id"], e["target_id"], e.get("strength", 0.8)] for e in data["edges"]]
    payload = {"nodes": nodes, "edges": edges}

    HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>重要节点框架 · 语义记忆面板</title>
<style>
  :root{ --bg:#0f1117; --panel:#1a1e2a; --line:#2a3040; --txt:#e6e9f0; --dim:#7a8299; --accent:#6C5CE7; --hot:#ff7b54; }
  *{ margin:0; padding:0; box-sizing:border-box; }
  body{ background:var(--bg); color:var(--txt); font-family:"Microsoft YaHei", sans-serif; height:100vh; display:flex; flex-direction:column; }
  header{ padding:10px 16px; background:var(--panel); border-bottom:1px solid var(--line); display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
  h1{ font-size:15px; color:var(--accent); }
  .tabs button, .controls button{ background:#232838; color:var(--txt); border:1px solid var(--line); border-radius:6px; padding:5px 12px; cursor:pointer; font-size:12px; }
  .tabs button.active{ background:var(--accent); border-color:var(--accent); }
  .controls{ display:flex; align-items:center; gap:8px; }
  .controls input{ background:#12151f; border:1px solid var(--line); color:var(--txt); border-radius:6px; padding:5px 10px; font-size:12px; width:200px; }
  .controls label{ font-size:12px; color:var(--dim); display:flex; align-items:center; gap:4px; }
  main{ flex:1; display:flex; min-height:0; }
  #stage{ flex:1; position:relative; overflow:hidden; cursor:grab; }
  #svg{ width:100%; height:100%; }
  #side{ width:270px; background:var(--panel); border-left:1px solid var(--line); padding:12px; overflow-y:auto; font-size:12px; }
  .node-card{ background:#232838; border:1px solid var(--line); border-radius:8px; padding:10px; margin-bottom:8px; }
  .node-card b{ color:var(--accent); }
  .node-card .row{ display:flex; justify-content:space-between; margin:3px 0; color:var(--dim); }
  .node-card .row span:last-child{ color:var(--txt); }
  .tag{ display:inline-block; background:#2a3040; border-radius:4px; padding:1px 6px; margin:2px; font-size:11px; }
  .dormant-tag{ color:#ff7b54; }
  #hint{ color:var(--dim); font-size:11px; padding:8px 0; }
  text{ fill:var(--dim); font-size:13px; pointer-events:none; font-weight:600; }
  circle{ cursor:pointer; stroke:#0f1117; stroke-width:1.5; }
  line{ stroke:var(--line); stroke-width:1.2; }
  .zoom-bar{ display:flex; align-items:center; gap:6px; margin-left:auto; }
  .zoom-bar button{ background:#232838; color:var(--txt); border:1px solid var(--line); border-radius:6px; padding:2px 10px; cursor:pointer; font-size:14px; line-height:1.4; }
  .zoom-bar button:hover{ background:var(--accent); }
  #zoomPct{ font-size:12px; color:var(--dim); min-width:44px; text-align:center; }
  #legend{ position:absolute; left:12px; bottom:12px; background:rgba(15,17,23,.85); border:1px solid var(--line); border-radius:8px; padding:8px 10px; font-size:11px; color:var(--dim); }
</style>
</head>
<body>
<header>
  <h1>重要节点框架 · 语义记忆面板</h1>
  <div class="tabs">
    <button id="btnCluster" class="active">聚类视图</button>
    <button id="btnLayers">分层视图</button>
    <button id="btnAttn">注意力演示</button>
  </div>
  <div class="controls">
    <input id="attnInput" placeholder="注意力词，如：直播 / 画图 / 注意力">
    <button id="btnHeat">热力图</button>
    <button id="btnFire">点火传播</button>
    <label><input type="checkbox" id="chkForget"> 遗忘模式</label>
  </div>
  <div class="zoom-bar">
    <button id="btnZoomOut" title="缩小">−</button>
    <span id="zoomPct">100%</span>
    <button id="btnZoomIn" title="放大">＋</button>
    <button id="btnZoomFit" title="适应窗口">适应</button>
  </div>
</header>
<main>
  <div id="stage">
    <svg id="svg"></svg>
    <div id="legend">点击节点查看详情 · 热力图按相关性着色 · 点火沿注意力扩散</div>
  </div>
  <div id="side"><div id="detail"><div class="node-card" style="color:var(--dim)">点击任意节点查看它的权重、来源与关联</div></div></div>
</main>
<script>
const DATA = __PAYLOAD__;

const svg = document.getElementById('svg');
const NS = 'http://www.w3.org/2000/svg';
let nodes = [], nodeEls = [], linkEls = [];
let mode = 'cluster';
const nodeById = {};

function size(){ W = svg.clientWidth; H = svg.clientHeight; if(!vbw || vbw<=0 || vbh<=0){ vbw=W; vbh=H; } }
window.addEventListener('resize', ()=>{ size(); applyLayout(); });

function build(){
  svg.innerHTML = '';
  nodes = DATA.nodes.map(n => ({...n}));
  nodes.forEach(n => nodeById[n.id] = n);
  linkEls = DATA.edges.map(e => {
    const l = document.createElementNS(NS,'line');
    svg.appendChild(l);
    return {el:l, a:e[0], b:e[1], s:e[2]};
  });
  nodeEls = nodes.map(n => {
    const g = document.createElementNS(NS,'g');
    const r = n.type==='leaf' ? 16 : 26;
    const circ = document.createElementNS(NS,'circle');
    circ.setAttribute('r', r);
    circ.setAttribute('id', 'c-'+n.id);
    g.appendChild(circ);
    const lbl = document.createElementNS(NS,'text');
    lbl.setAttribute('text-anchor','middle');
    lbl.setAttribute('y', r+15);
    g.appendChild(lbl);
    svg.appendChild(g);
    n.el = g; n.circ = circ; n.lbl = lbl; n.r = r;
    g.addEventListener('click', ()=>select(n.id));
    return g;
  });
}

function nodeColor(n){
  if(n.status==='dormant') return '#4a5060';
  if(n.type==='cluster') return '#6C5CE7';
  return '#3E8EF7';
}
function nodeFill(n, attn){
  if(attn && attn[n.id]!==undefined){
    const a = attn[n.id];
    if(a>=0.8) return '#ff5a4e';
    if(a>=0.5) return '#ff9f43';
    if(a>=0.25) return '#fdcb6e';
    return '#3a4152';
  }
  return nodeColor(n);
}
function strokeStyle(n){
  if(n.status==='dormant') return '5 3';
  return 'none';
}

function layoutCluster(){
  const abstracts = nodes.filter(n=>n.type==='abstract');
  const clusters = nodes.filter(n=>n.type==='cluster');
  const leaves = nodes.filter(n=>n.type==='leaf');
  const cx = W/2, cy = H/2;
  const R1 = Math.min(W,H)*0.34;   // 簇 距 中心/抽象节点
  const R2 = Math.min(W,H)*0.30;   // 叶子 距 所属簇（线拉长）
  // 抽象节点放正中央
  abstracts.forEach(a=>{ a.x = cx; a.y = cy; });
  const hasAbs = abstracts.length > 0;
  const nc = clusters.length || 1;
  clusters.forEach((c,i)=>{
    const ang = i/nc*2*Math.PI - Math.PI/2;
    const ox = hasAbs ? abstracts[0].x : cx;
    const oy = hasAbs ? abstracts[0].y : cy;
    c.x = ox + Math.cos(ang)*R1;
    c.y = oy + Math.sin(ang)*R1;
  });
  leaves.forEach(l=>{
    const ci = clusters.findIndex(c=>c.id===l.cluster_id);
    if(ci<0){ l.x = cx; l.y = cy; return; }
    const members = leaves.filter(x=>x.cluster_id===clusters[ci].id);
    const mi = members.findIndex(x=>x.id===l.id);
    const m = Math.max(members.length,1);
    const ang = -Math.PI/2 + (mi-(m-1)/2)*Math.PI/Math.max(m,1);
    l.x = clusters[ci].x + Math.cos(ang)*R2;
    l.y = clusters[ci].y + Math.sin(ang)*R2;
  });
}
function layoutLayers(){
  const order = ['leaf','cluster','abstract'];
  let idx = 0;
  order.forEach(t=>{
    const arr = nodes.filter(n=>n.type===t);
    const cnt = arr.length;
    arr.forEach((n,i)=>{
      n.x = (i+1) * W/(cnt+1);
      n.y = 50 + idx * (H-100)/Math.max(order.length,1);
    });
    if(cnt) idx++;
  });
}
function applyLayout(){
  linkEls.forEach(({el,a,b})=>{
    const na = nodeById[a], nb = nodeById[b];
    el.setAttribute('x1', na.x); el.setAttribute('y1', na.y);
    el.setAttribute('x2', nb.x); el.setAttribute('y2', nb.y);
  });
  nodes.forEach(n=>{
    const g = n.el;
    g.setAttribute('transform', `translate(${n.x},${n.y})`);
    n.lbl.textContent = n.name.length>14 ? n.name.slice(0,14)+'…' : n.name;
  });
}
function setMode(m){
  mode = m;
  document.getElementById('btnCluster').classList.toggle('active', m==='cluster');
  document.getElementById('btnLayers').classList.toggle('active', m==='layers');
  document.getElementById('btnAttn').classList.toggle('active', m==='attn');
  if(m==='cluster') layoutCluster();
  if(m==='layers') layoutLayers();
  if(m==='attn') layoutCluster();
  paintAll();
  if(m==='attn') playAttn(); else clearAttn();
}

// ---------- 注意力：相关性打分（与 Python 端一致：字符覆盖度） ----------
function relevance(n, query){
  if(!query) return 1;
  const text = (n.tags||[]).join('') + n.name + (n.content||'');
  let hits = 0;
  for(const ch of query){ if(text.includes(ch)) hits++; }
  return hits / query.length;
}
function attentionMap(query){
  const m = {};
  nodes.forEach(n=>m[n.id]=relevance(n, query));
  return m;
}

// ---------- 点火传播（激活扩散 + 注意力门控） ----------
function fire(startId, query, minRel=0.3, soft=true, threshold=0.25, initial=1.0){
  const attn = query ? attentionMap(query) : null;
  const getA = id => attn ? attn[id] : 1;
  if(attn && getA(startId) < minRel){
    let best = startId, bs = -1;
    for(const id in attn){ if(attn[id]>bs){ bs=attn[id]; best=id; } }
    startId = best;
  }
  const adj = {};
  DATA.edges.forEach(([a,b,s])=>{
    (adj[a]=adj[a]||[]).push([b,s]);
    (adj[b]=adj[b]||[]).push([a,s]);
  });
  const forgetOn = document.getElementById('chkForget').checked;
  const energy = {}; energy[startId] = initial;
  const fired = new Set();
  const queue = [[startId, initial]];
  while(queue.length){
    const [nid, e] = queue.shift();
    if(fired.has(nid)) continue;
    fired.add(nid);
    for(const [nb, strength] of (adj[nid]||[])){
      if(forgetOn && nodeById[nb].status==='dormant') continue; // 遗忘模式：休眠节点不参与
      if(getA(nb) < minRel) continue;                            // hard mask
      const gate = soft ? getA(nb) : 1;                          // soft gate
      const send = e * strength * gate;
      if(send < threshold) continue;
      energy[nb] = (energy[nb]||0) + send;
      queue.push([nb, energy[nb]]);
    }
  }
  return {energy, attn};
}

// ---------- 绘制：热力图 / 点火 / 遗忘 ----------
let currentAttn = null, currentEnergy = null;
function paintAll(){
  const q = document.getElementById('attnInput').value.trim();
  const forgetOn = document.getElementById('chkForget').checked;
  const heatOn = document.getElementById('btnHeat').classList.contains('active');
  currentAttn = (heatOn && q) ? attentionMap(q) : null;
  const show = currentEnergy || currentAttn;
  nodeEls.forEach(g=>{
    const n = g.__n || (g.__n = nodes.find(x=>x.el===g));
    const id = n.id;
    n.circ.setAttribute('fill', nodeFill(n, show ? (currentAttn||{}) : null));
    n.circ.setAttribute('stroke-dasharray', strokeStyle(n));
    if(currentEnergy && currentEnergy[id]){
      n.lbl.textContent = (n.name.length>10?n.name.slice(0,10)+'…':n.name) + '  E:'+currentEnergy[id].toFixed(2);
    } else {
      n.lbl.textContent = n.name.length>14 ? n.name.slice(0,14)+'…' : n.name;
    }
  });
  linkEls.forEach(({el,a,b})=>{
    let col = 'var(--line)';
    if(show){
      const relA = currentAttn ? currentAttn[a] : 1;
      const relB = currentAttn ? currentAttn[b] : 1;
      const avg = (relA+relB)/2;
      if(currentEnergy && currentEnergy[a] && currentEnergy[b]) col = '#ff5a4e';
      else if(currentAttn && avg>=0.5) col = '#ff9f43';
      else if(currentAttn && avg>=0.25) col = '#fdcb6e';
      else col = '#333a4d';
    }
    if(forgetOn && (nodeById[a].status==='dormant' || nodeById[b].status==='dormant')) col = '#2a3040';
    el.setAttribute('stroke', col);
  });
}

// ---------- 注意力演示（原有动画） ----------
const attnPaths = (() => {
  const clusters = DATA.nodes.filter(n=>n.type==='cluster');
  const paths = [];
  clusters.forEach(c=>{
    const mem = DATA.nodes.filter(n=>n.type==='leaf' && n.cluster_id===c.id);
    paths.push([c.id, ...mem.map(m=>m.id)]);
  });
  return paths;
})();
function clearAttn(){
  currentEnergy = null;
  document.getElementById('btnHeat').classList.remove('active');
  paintAll();
}
let attnTimer = null;
function playAttn(){
  clearInterval(attnTimer);
  currentEnergy = null;
  let p = 0;
  attnTimer = setInterval(()=>{
    const path = attnPaths[p % attnPaths.length];
    const set = new Set(path);
    currentEnergy = {};
    set.forEach(id=>currentEnergy[id] = 1);
    linkEls.forEach(({el,a,b})=>{
      el.setAttribute('stroke', set.has(a)&&set.has(b) ? '#ff5a4e' : 'var(--line)');
    });
    nodeEls.forEach(g=>{
      const n = g.__n;
      n.circ.setAttribute('fill', set.has(n.id) ? '#ff5a4e' : nodeColor(n));
    });
    p++;
  }, 900);
}

// ---------- 交互 ----------
function select(id){
  if(zoomMoved){ zoomMoved = false; return; }
  const n = nodeById[id];
  const rel = DATA.edges.filter(e=>e[0]===id||e[1]===id).length;
  const q = document.getElementById('attnInput').value.trim();
  const r = q ? relevance(n, q).toFixed(2) : '—';
  const box = document.getElementById('detail');
  box.innerHTML = `
    <div class="node-card"><b>${n.name}</b>
      <div class="row"><span>类型</span><span>${n.type==='leaf'?'细节':'簇'}</span></div>
      <div class="row"><span>权重</span><span>${n.weight}</span></div>
      <div class="row"><span>使用次数</span><span>${n.usage_count}</span></div>
      <div class="row"><span>置信度</span><span>${n.confidence}</span></div>
      <div class="row"><span>关联数</span><span>${rel}</span></div>
      <div class="row"><span>注意力相关度</span><span>${r}</span></div>
      <div class="row"><span>状态</span><span class="${n.status==='dormant'?'dormant-tag':''}">${n.status==='dormant'?'休眠(可复习唤醒)':'活跃'}</span></div>
      <div>${(n.tags||[]).map(t=>`<span class="tag">${t}</span>`).join('')}</div>
      <div style="color:var(--dim);margin-top:6px">${n.content||''}</div>
    </div>`;
  nodeEls.forEach(g=>{ g.__n.circ.setAttribute('stroke','#0f1117'); });
  n.circ.setAttribute('stroke','#fff');
  // 点火传播：有注意力词时，点节点即沿注意力扩散
  if(document.getElementById('btnHeat').classList.contains('active')){
    currentEnergy = fire(id, q).energy;
    paintAll();
  }
}

document.getElementById('btnCluster').onclick = ()=>setMode('cluster');
document.getElementById('btnLayers').onclick = ()=>setMode('layers');
document.getElementById('btnAttn').onclick = ()=>setMode('attn');
document.getElementById('btnHeat').onclick = ()=>{
  clearInterval(attnTimer);
  const b = document.getElementById('btnHeat');
  b.classList.toggle('active');
  currentEnergy = null;
  paintAll();
};
document.getElementById('btnFire').onclick = ()=>{
  clearInterval(attnTimer);
  const q = document.getElementById('attnInput').value.trim();
  if(!q){ alert('先输入注意力词再点火'); return; }
  // 点火点：当前选中节点或注意力最高的节点
  let start = null;
  nodeEls.forEach(g=>{ if(g.__n.circ.getAttribute('stroke')==='#fff') start = g.__n.id; });
  if(!start){ const m = attentionMap(q); start = Object.keys(m).reduce((a,b)=>m[a]>=m[b]?a:b); }
  currentEnergy = fire(start, q).energy;
  document.getElementById('btnHeat').classList.add('active');
  paintAll();
};
document.getElementById('attnInput').addEventListener('keydown', e=>{ if(e.key==='Enter') document.getElementById('btnHeat').click(); });
document.getElementById('chkForget').onchange = ()=>{ paintAll(); };

// ---------- 缩放与平移（viewBox 方案） ----------
let vbx = 0, vby = 0, vbw = 0, vbh = 0, zoomMoved = false;
function svgRect(){ return svg.getBoundingClientRect(); }
function applyVB(){
  svg.setAttribute('viewBox', [vbx, vby, vbw, vbh].join(' '));
  document.getElementById('zoomPct').textContent = Math.round(W / vbw * 100) + '%';
}
function zoomAt(clientX, clientY, factor){
  const r = svgRect();
  const mx = (clientX - r.left) / r.width, my = (clientY - r.top) / r.height;
  const wx = vbx + mx * vbw, wy = vby + my * vbh;
  let nw = vbw * factor;
  nw = Math.min(Math.max(nw, W / 8), W / 0.15);      // 放大上限8x / 缩小下限15%
  const nh = nw * (vbh / vbw);
  vbx = wx - mx * nw; vby = wy - my * nh; vbw = nw; vbh = nh;
  applyVB();
}
function zoomFit(){ vbx = 0; vby = 0; vbw = W; vbh = H; applyVB(); }
svg.addEventListener('wheel', e => {
  e.preventDefault();
  zoomAt(e.clientX, e.clientY, e.deltaY < 0 ? 1 / 1.2 : 1.2);
}, { passive:false });
let dragState = null;
svg.addEventListener('mousedown', e => {
  if(e.button !== 0) return;
  const r = svgRect();
  dragState = { sx: e.clientX, sy: e.clientY, vbx, vby, ratio: vbw / r.width };
  zoomMoved = false;
  svg.style.cursor = 'grabbing';
});
window.addEventListener('mousemove', e => {
  if(!dragState) return;
  const dx = e.clientX - dragState.sx, dy = e.clientY - dragState.sy;
  if(Math.abs(dx) > 4 || Math.abs(dy) > 4) zoomMoved = true;
  vbx = dragState.vbx - dx * dragState.ratio;
  vby = dragState.vby - dy * dragState.ratio;
  applyVB();
});
window.addEventListener('mouseup', () => { dragState = null; svg.style.cursor = 'grab'; });
document.getElementById('btnZoomIn').onclick = () => {
  const r = svgRect(); zoomAt(r.left + r.width/2, r.top + r.height/2, 1 / 1.25);
};
document.getElementById('btnZoomOut').onclick = () => {
  const r = svgRect(); zoomAt(r.left + r.width/2, r.top + r.height/2, 1.25);
};
document.getElementById('btnZoomFit').onclick = zoomFit;
size(); build(); setMode('cluster'); zoomFit();
</script>
</body>
</html>
"""

    html = HTML.replace("__PAYLOAD__", json.dumps(payload, ensure_ascii=False))

    outs = []
    if out_desktop:
        outs.append(out_desktop)
    if out_workspace:
        outs.append(out_workspace)
    for out in outs:
        with open(out, "w", encoding="utf-8") as f:
            f.write(html)
        print("已生成:", out, f"({len(html)} bytes)")
    return outs


if __name__ == "__main__":
    build_panel(out_desktop=OUT_DESKTOP)
