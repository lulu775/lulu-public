# -*- coding: utf-8 -*-
"""重下并用**别名表**补齐 7 个词（繁体标题 ≠ 简体词，之前就是这么漏的）。
下载走 curl（走系统代理，已验证可通 hf-mirror），边下边扫、只留命中的词，然后删原件。
"""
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
BASE = "https://hf-mirror.com"
DS = "fjcanyue/wikipedia-zh-cn"
FN = "wikipedia-zh-cn-20240901.json"
TMP = os.path.join(DIR, "_refetch.json")

# 词 → 可能出现在维基里的标题（繁简、别名都列上）
ALIAS = {
    "频率": ["頻率", "频率", "角频率"],
    "酸碱": ["酸鹼", "酸碱", "酸鹼理論", "酸碱理论", "酸"],
    "统计": ["統計", "统计", "統計學", "统计学"],
    "DNA": ["脫氧核糖核酸", "脱氧核糖核酸", "去氧核糖核酸", "DNA"],
    "进化": ["演化", "進化", "进化", "演化論", "进化论"],
    "方差": ["變異數", "方差", "变异数", "變方"],
    "回归": ["迴歸", "回归", "迴歸分析", "回归分析", "線性迴歸"],
}
WANT = {a for v in ALIAS.values() for a in v}

url = f"{BASE}/datasets/{DS}/resolve/main/{urllib.parse.quote(FN)}"
print(f"[下载] {url}")
r = subprocess.run(["curl.exe", "-sL", "--max-time", "1800", "-A",
                    "Mozilla/5.0", "-o", TMP, url], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
if not os.path.exists(TMP) or os.path.getsize(TMP) < 10_000_000:
    print(f"[失败] curl {r.returncode} {(r.stderr or '')[:100]}")
    sys.exit(1)
print(f"[下载完成] {os.path.getsize(TMP)/1024/1024:.0f} MB")

# 流式扫描：按对象切（每行一个对象 或 数组里的 {...}）
found = {}
OBJ = re.compile(r'\{\s*"title"\s*:\s*"([^"]{1,60})".*?\}\s*(?=,\s*\{|\s*\]|\s*$)', re.S)
buf = ""
with io.open(TMP, encoding="utf-8", errors="replace") as f:
    while True:
        chunk = f.read(8 << 20)
        if not chunk:
            break
        buf += chunk
        parts = buf.split("\n")
        buf = parts.pop()
        for ln in parts:
            s = ln.strip().rstrip(",")
            if not (s.startswith("{") and '"title"' in s):
                continue
            m = re.match(r'\{\s*"title"\s*:\s*"([^"]+)"', s)
            if not m or m.group(1) not in WANT:
                continue
            try:
                d = json.loads(s)
            except Exception:                         # noqa: BLE001
                continue
            body = str(d.get("text") or d.get("extract") or "").strip()
            if body:
                found.setdefault(m.group(1), body)

print(f"[命中] {len(found)} 个标题：{list(found)[:10]}")
try:
    import opencc
    cc = opencc.OpenCC("t2s")
except Exception:                                     # noqa: BLE001
    cc = None
n = 0
for term, aliases in ALIAS.items():
    body = next((found[a] for a in aliases if a in found), None)
    if not body:
        print(f"  ✗ {term}：别名 {aliases} 都没命中")
        continue
    io.open(os.path.join(DIR, f"{term}.txt"), "w", encoding="utf-8").write(
        cc.convert(body) if cc else body)
    n += 1
    print(f"  ✓ {term}（{len(body)} 字）")
print(f"[补齐] {n}/{len(ALIAS)}")
os.remove(TMP)
print("[清理] 原始文件已删")

print("\n[入库+读+体检]")
subprocess.run([sys.executable, "wiki_grab.py", "--feed", "--local-only"])
