# -*- coding: utf-8 -*-
"""在 GitHub（唯一稳定通道）上找中文教材/科普语料（ghbooks.py）。
先探测一批已知仓库的 raw 文件在不在，再下能下的、抽正文、入库。每个请求 8 秒超时。"""
import io
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
DIR = "corpus/science"
os.makedirs(DIR, exist_ok=True)
UA = ["-A", "Mozilla/5.0"]
RAW = "https://raw.githubusercontent.com/"

CAND = [
    ("ailearning", "apachecn/ailearning/master/README.md"),
    ("math-notes", "apachecn/math/master/README.md"),
    ("ds-notes", "apachecn/ds-ai-tech-notes/master/README.md"),
    ("alg-book", "labuladong/fucking-algorithm/master/README.md"),
    ("freeprog-zh", "justjavac/free-programming-books-zh_CN/master/README.md"),
    ("poetry", "chinese-poetry/chinese-poetry/master/README.md"),
    ("ml-book", "apachecn/hands-on-ml-zh/master/README.md"),
]


def curl(url, out=None, timeout=8):
    args = ["curl.exe", "-sL", "--max-time", str(timeout)] + UA + ["-w", "%{http_code}"]
    args += (["-o", out, url] if out else [url])
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "").strip()[-3:]


print("=== 探测 GitHub raw ===")
alive = []
for name, path in CAND:
    url = RAW + path
    code, http = curl(url)
    ok = code == 0 and http == "200"
    print(f"  {'✅' if ok else '❌'} {name:<12} {http}  {path}")
    if ok:
        alive.append((name, path))

if not alive:
    sys.exit("一个都不通（GitHub 也开始不稳了）")

# 下载能下的 md，抽正文（去掉链接/图片/代码块）
picked = 0
for name, path in alive:
    url = RAW + path
    tmp = os.path.join(DIR, f"_gh_{name}.md")
    code, http = curl(url, tmp, 20)
    if code != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 20_000:
        print(f"  {name}: 内容太小（{os.path.getsize(tmp) if os.path.exists(tmp) else 0} 字节），跳过")
        continue
    txt = io.open(tmp, encoding="utf-8", errors="replace").read()
    lines = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.startswith(("!", "[", "|", "```", ">", "<")):
            continue
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)      # 链接只留文字
        s = re.sub(r"^#+\s*", "", s)
        s = re.sub(r"[*_`]", "", s)
        if len(s) >= 15 and any("\u4e00" <= c <= "\u9fff" for c in s):
            lines.append(s)
    body = "\n".join(lines)
    if len(body) < 3000:
        print(f"  {name}: 中文正文太少（{len(body)} 字），跳过")
        continue
    out = os.path.join(DIR, f"_gh_{name}.txt")
    io.open(out, "w", encoding="utf-8").write(body)
    os.remove(tmp)
    picked += 1
    print(f"  {name}: 正文 {len(body)/10000:.1f} 万字 → {os.path.basename(out)}")
    if picked >= 3:
        break

if picked:
    print("\n[入库+读+体检]")
    subprocess.run([sys.executable, "wiki_grab.py", "--feed", "--local-only"])
else:
    print("没有可用的正文文件")
