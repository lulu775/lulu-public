# -*- coding: utf-8 -*-
"""用 curl.exe（走系统代理，已验证能连 hf-mirror）取维基摘要，抽 34 个词，转简体。"""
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
CANDS = ["zetavg/wikipedia_random_page_summaries_zh_tw_100k",
         "yuhuanstudio/wikipedia-zh", "fjcanyue/wikipedia-zh-cn"]
TERMS = ["方程", "导数", "拓扑", "定理", "数列", "力", "熵", "动量", "磁场", "量子力学",
         "相对论", "光速", "波", "频率", "压强", "化学键", "化合物", "酸碱", "氧化", "溶液",
         "函数", "概率", "统计", "细胞", "基因", "DNA", "蛋白质", "进化", "恒星", "行星",
         "星系", "黑洞", "宇宙", "引力波"]


def curl(args, timeout=180):
    return subprocess.run(["curl.exe", "-sL", "--max-time", str(timeout)] + args,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


for ds in CANDS:
    r = curl([f"{BASE}/api/datasets/{ds}"], 60)
    txt = (r.stdout or "").strip()
    if not txt.startswith("{"):
        print(f"[跳过] {ds}：{r.returncode} {(r.stderr or txt)[:80]}")
        continue
    info = json.loads(txt)
    files = [s["rfilename"] for s in info.get("siblings", [])]
    print(f"[{ds}] {len(files)} 个文件：{files[:8]}")
    data = [f for f in files if f.lower().endswith((".jsonl", ".json", ".csv"))]
    if not data:
        continue
    fn = data[0]
    out = os.path.join(DIR, "_wiki_raw" + os.path.splitext(fn)[1])
    print(f"[下载] {fn}")
    r2 = curl(["-o", out, f"{BASE}/datasets/{ds}/resolve/main/{urllib.parse.quote(fn)}"], 900)
    if not os.path.exists(out) or os.path.getsize(out) < 1000:
        print(f"  下载失败：{r2.returncode} {(r2.stderr or '')[:80]}")
        continue
    print(f"  成功 {os.path.getsize(out)/1024/1024:.1f} MB → {out}")
    try:
        import opencc
        cc = opencc.OpenCC("t2s")
    except Exception:                                 # noqa: BLE001
        cc = None
    hit = 0
    with io.open(out, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:                         # noqa: BLE001
                continue
            title = str(d.get("title") or d.get("name") or "").strip()
            body = str(d.get("text") or d.get("summary") or d.get("extract") or "").strip()
            if not title or not body:
                continue
            t2 = cc.convert(title) if cc else title
            if t2 in TERMS:
                io.open(os.path.join(DIR, f"{t2}.txt"), "w", encoding="utf-8").write(
                    cc.convert(body) if cc else body)
                hit += 1
    print(f"[抽取] 命中 {hit}/{len(TERMS)} 个词")
    if hit == 0:
        with io.open(out, encoding="utf-8", errors="replace") as f:
            print("  结构抽样：", f.readline()[:300])
    if hit:
        break
