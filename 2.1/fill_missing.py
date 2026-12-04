# -*- coding: utf-8 -*-
"""补齐没命中的词（改从百度百科取一句定义）+ 删掉 1.1GB 原始下载 + 再跑一遍入库/体检。"""
import html
import io
import os
import re
import subprocess
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
DIR = "corpus/science"
TERMS = ["方程", "导数", "拓扑", "定理", "数列", "力", "熵", "动量", "磁场", "量子力学",
         "相对论", "光速", "波", "频率", "压强", "化学键", "化合物", "酸碱", "氧化", "溶液",
         "函数", "概率", "统计", "细胞", "基因", "DNA", "蛋白质", "进化", "恒星", "行星",
         "星系", "黑洞", "宇宙", "引力波", "方差", "回归"]
UA = ["-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"]

missing = [t for t in TERMS if not os.path.exists(os.path.join(DIR, f"{t}.txt"))]
print(f"[缺口] {len(missing)} 个词：{missing}")

got = 0
for t in missing:
    url = "https://baike.baidu.com/item/" + urllib.parse.quote(t)
    r = subprocess.run(["curl.exe", "-sL", "--max-time", "25"] + UA + [url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    body = r.stdout or ""
    m = (re.search(r'<meta\s+name="description"\s+content="([^"]{20,600})"', body)
         or re.search(r'<meta\s+property="og:description"\s+content="([^"]{20,600})"', body))
    if not m:
        print(f"  ✗ {t}：没取到描述（{len(body)} 字节）")
        continue
    txt = html.unescape(m.group(1)).strip()
    io.open(os.path.join(DIR, f"{t}.txt"), "w", encoding="utf-8").write(txt)
    got += 1
    print(f"  ✓ {t}（{len(txt)} 字）{txt[:40]}…")
print(f"[补齐] 成功 {got}/{len(missing)}")

raw = os.path.join(DIR, "_wiki_raw.json")
if os.path.exists(raw):
    mb = os.path.getsize(raw) / 1024 / 1024
    os.remove(raw)
    print(f"[清理] 删掉原始下载 {mb:.0f} MB")

print("\n[入库+读+体检]")
subprocess.run([sys.executable, "wiki_grab.py", "--feed", "--local-only"])
