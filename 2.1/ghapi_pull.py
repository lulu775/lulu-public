# -*- coding: utf-8 -*-
"""从 GitHub 拉教材正文（ghapi_pull.py）：API 列目录 → raw 批量下 → 抽正文 → 入库 → 让她读。"""
import io
import json
import os
import re
import subprocess
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
DIR = "corpus/science"
os.makedirs(DIR, exist_ok=True)
UA = ["-A", "Mozilla/5.0"]
RAW = "https://raw.githubusercontent.com/"
REPOS = [("apachecn", "ailearning"), ("apachecn", "math"), ("apachecn", "ds-ai-tech-notes")]
MAXF, MAXCH = 80, 3_000_000


def curl(url, timeout=12):
    r = subprocess.run(["curl.exe", "-sL", "--max-time", str(timeout)] + UA + [url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "")


def strip_md(t):
    out = []
    for ln in t.splitlines():
        s = ln.strip()
        if not s or s.startswith(("![", "[", "|", "```", ">", "<!--")):
            continue
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"^#+\s*", "", s)
        s = re.sub(r"[*_`]", "", s)
        if len(s) >= 15 and any("\u4e00" <= c <= "\u9fff" for c in s):
            out.append(s)
    return "\n".join(out)


total_files, total_chars = 0, 0
for owner, repo in REPOS:
    code, out = curl(f"https://api.github.com/repos/{owner}/{repo}/git/trees/master?recursive=1", 25)
    if code != 0 or not out.strip().startswith("{"):
        print(f"[{repo}] API 不通（code={code}），跳过")
        continue
    try:
        paths = [e["path"] for e in json.loads(out).get("tree", [])
                 if e.get("type") == "blob" and e["path"].lower().endswith(".md")]
    except Exception:                                 # noqa: BLE001
        print(f"[{repo}] 解析失败")
        continue
    docs = [p for p in paths if "/docs/" in p or p.startswith("docs/")][:MAXF]
    print(f"[{repo}] md {len(paths)} 个｜取 {len(docs)} 个")
    buf = []
    for p in docs:
        code, txt = curl(RAW + f"{owner}/{repo}/master/{urllib.parse.quote(p)}", 12)
        if code != 0 or len(txt) < 500:
            continue
        body = strip_md(txt)
        if len(body) < 300:
            continue
        buf.append(body)
        total_files += 1
        total_chars += len(body)
        if total_chars >= MAXCH:
            break
    if buf:
        f = os.path.join(DIR, f"_gh_{repo}_docs.txt")
        io.open(f, "w", encoding="utf-8").write("\n".join(buf))
        print(f"   写出 {sum(len(b) for b in buf)/10000:.1f} 万字 → {os.path.basename(f)}")
    if total_chars >= MAXCH:
        break

print(f"\n共 {total_files} 个 md、{total_chars/10000:.1f} 万字")
if total_chars < 20_000:
    sys.exit("正文太少，换仓库或换路径再试")
print("\n[入库+读+体检]")
subprocess.run([sys.executable, "wiki_grab.py", "--feed", "--local-only"])
