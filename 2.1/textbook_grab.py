# -*- coding: utf-8 -*-
"""找教材类中文语料并入库（textbook_grab.py）——走 curl（走系统代理，实测可通 hf-mirror）。"""
import io
import json
import os
import subprocess
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
DIR = "corpus/science"
os.makedirs(DIR, exist_ok=True)
BASE = "https://hf-mirror.com"
QUERIES = ["textbook chinese", "chinese textbook", "math chinese corpus",
           "physics chinese", "science chinese", "baike", "encyclopedia chinese"]
UA = ["-A", "Mozilla/5.0"]


def curl(url, timeout=60, out=None):
    args = ["curl.exe", "-sL", "--max-time", str(timeout)] + UA
    if out:
        args += ["-o", out, url]
    else:
        args += [url]
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "")


def pick_text(tmp):
    texts = []
    with io.open(tmp, encoding="utf-8", errors="replace") as f:
        head = f.read(4096)
    if head.lstrip().startswith("["):
        try:
            arr = json.load(io.open(tmp, encoding="utf-8", errors="replace"))
        except Exception:                             # noqa: BLE001
            return ""
        for d in (arr[:20000] if isinstance(arr, list) else []):
            if isinstance(d, dict):
                texts.append(str(d.get("text") or d.get("content")
                                 or d.get("completion") or ""))
        return "\n".join(t for t in texts if len(t) > 20)
    for ln in io.open(tmp, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
            texts.append(str(d.get("text") or d.get("content")
                             or d.get("completion") or ""))
        except Exception:                             # noqa: BLE001
            texts.append(ln)
    return "\n".join(t for t in texts if len(t) > 20)


cands = []
for q in QUERIES:
    code, out = curl(f"{BASE}/api/datasets?search={urllib.parse.quote(q)}&limit=6", 25)
    if code != 0 or not out.strip().startswith("["):
        print(f"[{q}] 查询失败 code={code}")
        continue
    try:
        arr = json.loads(out)
    except Exception:                                 # noqa: BLE001
        print(f"[{q}] 解析失败")
        continue
    print(f"[{q}] {len(arr)} 个：{[d.get('id') for d in arr][:4]}")
    cands += [d.get("id") for d in arr if d.get("id")]
cands = list(dict.fromkeys(cands))
if not cands:
    sys.exit("没查到任何数据集（网络不稳，可稍后重试）")
print(f"\n候选 {len(cands)} 个，逐个找可下的文本文件…")

done = False
for ds in cands:
    if done:
        break
    code, out = curl(f"{BASE}/api/datasets/{ds}", 25)
    if code != 0 or not out.strip().startswith("{"):
        continue
    try:
        files = [s["rfilename"] for s in json.loads(out).get("siblings", [])]
    except Exception:                                 # noqa: BLE001
        continue
    data = [f for f in files if f.lower().endswith((".jsonl", ".json", ".txt", ".csv"))]
    if not data:
        continue
    fn = min(data, key=len)
    print(f"[{ds}] 取 {fn}")
    url = f"{BASE}/datasets/{ds}/resolve/main/{urllib.parse.quote(fn)}"
    tmp = os.path.join(DIR, "_tb_tmp" + os.path.splitext(fn)[1])
    code, _ = curl(url, 240, tmp)
    if code != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 100_000:
        print(f"   下载失败 code={code}")
        continue
    print(f"   下载 {os.path.getsize(tmp)/1024/1024:.1f} MB")
    buf = pick_text(tmp)
    if len(buf) < 50_000:
        print(f"   提取文本太少（{len(buf)} 字），跳过")
        os.remove(tmp)
        continue
    out = os.path.join(DIR, "_tbook_" + ds.replace("/", "_")[:40] + ".txt")
    io.open(out, "w", encoding="utf-8").write(buf)
    print(f"   写出 {len(buf)/10000:.1f} 万字 → {os.path.basename(out)}")
    os.remove(tmp)
    done = True

print("\n[入库+读+体检]")
subprocess.run([sys.executable, "wiki_grab.py", "--feed", "--local-only"])
