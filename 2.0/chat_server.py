# -*- coding: utf-8 -*-
"""
对话窗口服务器 (1.2)
=====================
python chat_server.py [--port 8765] [--learn]

浏览器打开 http://127.0.0.1:8765 就是对话窗口：
  - 输入一句话回车，系统回忆记忆并回复
  - 可选填标签（逗号分隔）更精准
  - 勾选"记住"= 学习模式，新话题说 2 次就开坑记住
"""
import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>对话窗口 · 自适应记忆 1.2</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: "Microsoft YaHei", system-ui, sans-serif;
         background: #0f172a; color: #e2e8f0; height: 100vh; display: flex;
         flex-direction: column; }
  header { padding: 12px 18px; background: #1e293b; border-bottom: 1px solid #334155;
           display: flex; justify-content: space-between; align-items: center; }
  header h1 { font-size: 16px; font-weight: 600; }
  header .status { font-size: 12px; color: #94a3b8; }
  #msgs { flex: 1; overflow-y: auto; padding: 16px; display: flex;
          flex-direction: column; gap: 10px; }
  .msg { max-width: 78%; padding: 9px 13px; border-radius: 12px; font-size: 14px;
         line-height: 1.6; word-break: break-word; white-space: pre-wrap; }
  .user { align-self: flex-end; background: #2563eb; border-bottom-right-radius: 3px; }
  .bot  { align-self: flex-start; background: #1e293b; border: 1px solid #334155;
          border-bottom-left-radius: 3px; }
  .bot .ev { margin-top: 6px; font-size: 11px; color: #64748b; border-top: 1px dashed #334155;
             padding-top: 5px; }
  .bot .learned { margin-top: 4px; font-size: 11px; color: #34d399; }
  #inputbar { display: flex; gap: 8px; padding: 12px 16px; background: #1e293b;
              border-top: 1px solid #334155; align-items: center; flex-wrap: wrap; }
  #inputbar input[type=text] { flex: 1; min-width: 160px; padding: 10px 12px;
              border-radius: 10px; border: 1px solid #475569; background: #0f172a;
              color: #e2e8f0; font-size: 14px; outline: none; }
  #inputbar input[type=text]:focus { border-color: #3b82f6; }
  #inputbar input[type=text]::placeholder { color: #64748b; }
  #tags { width: 150px; }
  button { padding: 10px 18px; border: none; border-radius: 10px; background: #2563eb;
           color: #fff; font-size: 14px; cursor: pointer; }
  button:hover { background: #1d4ed8; }
  label.learn { font-size: 13px; color: #94a3b8; display: flex; align-items: center; gap: 5px; }
  .hint { font-size: 11px; color: #64748b; width: 100%; margin-top: 4px; }
</style>
</head>
<body>
<header>
  <h1>💬 对话窗口 · 自适应记忆 1.2</h1>
  <div class="status" id="status">已连接</div>
</header>
<div id="msgs"></div>
<div id="inputbar">
  <input type="text" id="text" placeholder="输入一句话，例如：你还记得我喜欢看直播吗" autofocus>
  <input type="text" id="tags" placeholder="标签(可选)，如：画图,绘画">
  <label class="learn"><input type="checkbox" id="learn"> 记住</label>
  <button id="send">发送</button>
  <div class="hint">勾选"记住"后，带标签的新话题说 2 次就会被记为记忆；退出窗口请直接关掉本页。</div>
</div>
<script>
const msgs = document.getElementById("msgs");
const textEl = document.getElementById("text");
const tagsEl = document.getElementById("tags");
const learnEl = document.getElementById("learn");
const sendBtn = document.getElementById("send");

function addMsg(role, content, extra) {
  const div = document.createElement("div");
  div.className = "msg " + role;
  div.textContent = content;
  if (extra) {
    const e = document.createElement("div");
    e.className = extra.cls || "ev";
    e.textContent = extra.text || "";
    div.appendChild(e);
  }
  msgs.appendChild(div);
  msgs.scrollTop = msgs.scrollHeight;
}

async function send() {
  const text = textEl.value.trim();
  if (!text) {
    textEl.focus();
    textEl.style.borderColor = "#ef4444";
    setTimeout(() => { textEl.style.borderColor = ""; }, 800);
    return;
  }
  const tags = tagsEl.value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  const learn = learnEl.checked;
  addMsg("user", text + (tags.length ? "\\n# " + tags.join("、") : ""));
  textEl.value = "";
  sendBtn.disabled = true;
  sendBtn.textContent = "思考中…";
  addMsg("bot", "…");
  try {
    const r = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, tags, learn })
    });
    const d = await r.json();
    const msgsList = document.querySelectorAll("#msgs .bot");
    if (msgsList.length) msgsList[msgsList.length - 1].remove();
    if (d.error) { addMsg("bot", "出错了：" + d.error); return; }
    const evs = (d.evidence || []).map(e =>
      e.name + "(" + e.type + " · " + e.energy + ")").join(" ｜ ");
    const learned = d.learned ? "  ✓ 已记住" : "";
    addMsg("bot", d.reply, {
      cls: learned ? "learned" : "ev",
      text: learned ? "已记住并重新聚类" : (evs ? "记忆依据：" + evs : "")
    });
  } catch (err) {
    addMsg("bot", "请求失败：" + err);
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = "发送";
    textEl.focus();
  }
}

sendBtn.onclick = send;
let composing = false;
textEl.addEventListener("compositionstart", () => { composing = true; });
textEl.addEventListener("compositionend", () => { composing = false; });
textEl.addEventListener("keydown", e => {
  if (composing) return;
  if (e.key === "Enter") { e.preventDefault(); send(); }
});
tagsEl.addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); send(); }
});
window.onerror = function (msg) { addMsg("bot", "页面脚本错误：" + msg); };
addMsg("bot", "窗口开好了～输入一句话，我来回忆记忆并回复。勾选「记住」再输入 #标签，新话题我会学下来。");
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[chat_server] %s\n" % (fmt % args))

    def _log_req(self, kind, path, ok=True, err=""):
        import threading
        sys.stderr.write(
            "[chat_server] [%s] %s %s %s%s\n"
            % (threading.current_thread().name, kind, path,
               "OK" if ok else "FAIL", (" " + err) if err else ""))

    def do_GET(self):
        self._log_req("GET", self.path, True, "start")
        p = self.path.split("?", 1)[0]
        if p == "/" or p == "/index.html":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def do_POST(self):
        self._log_req("POST", self.path, True, "start")
        if self.path != "/api/chat":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            body = json.loads(raw)
        except Exception:
            body = {}
        text = (body.get("text") or "").strip()
        tags = body.get("tags") or []
        learn = bool(body.get("learn"))

        from respond import DialogResponder
        rd = DialogResponder("demo_cluster.json")
        reply, ev = rd.respond(text, tags)

        learned = False
        if learn and tags:
            try:
                from chat import relearn
                relearn(text, tags)
                rd = DialogResponder("demo_cluster.json")
                reply, ev = rd.respond(text, tags)
                learned = True
            except Exception as exc:
                reply += f"\n(学习失败: {exc})"

        evidence = [
            {"name": n["name"], "type": n["type"], "energy": e, "relevance": rel}
            for _nid, e, n, rel in ev
        ]
        out = json.dumps({
            "reply": reply,
            "evidence": evidence,
            "learned": learned,
        }, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        try:
            self.wfile.write(out)
        except Exception as exc:
            self._log_req("POST", self.path, False, str(exc))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}"
    print("=" * 46)
    print("对话窗口已启动:", url)
    print("按 Ctrl+C 停止")
    print("=" * 46)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        srv.shutdown()


if __name__ == "__main__":
    main()
