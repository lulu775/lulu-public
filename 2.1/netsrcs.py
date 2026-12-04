# -*- coding: utf-8 -*-
"""网络体检（netsrcs.py）—— 先看哪些源真的能用，再决定让她用哪个。

每个源 8 秒超时（不让她在死路上等 20 秒），只报事实：
DNS 通不通、TCP/TLS 能不能建连、第一字节什么时候到。
"""
import json
import socket
import subprocess
import sys
import time
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRCS = [
    ("维基摘要", "https://zh.wikipedia.org/api/rest_v1/page/summary/{q}", "熵"),
    ("百度百科", "https://baike.baidu.com/item/{q}", "熵"),
    ("hf-mirror API", "https://hf-mirror.com/api/datasets?search=chinese&limit=1", ""),
    ("hf-mirror 文件", "https://hf-mirror.com/datasets/fjcanyue/wikipedia-zh-cn/resolve/main/README.md", ""),
    ("github raw", "https://raw.githubusercontent.com/chinese-poetry/chinese-poetry/master/README.md", ""),
]


def dns(host):
    t0 = time.time()
    try:
        ip = socket.gethostbyname(host)
        return ip, round((time.time() - t0) * 1000)
    except Exception as e:                            # noqa: BLE001
        return f"DNS失败({type(e).__name__})", -1


print("=== 网络体检（每个源 8 秒超时）===")
for name, tpl, q in SRCS:
    url = tpl.format(q=urllib.parse.quote(q)) if q else tpl
    host = urllib.parse.urlparse(url).hostname
    ip, ms = dns(host)
    t0 = time.time()
    r = subprocess.run(["curl.exe", "-sL", "-o", "NUL", "-w", "%{http_code} %{time_starttransfer}",
                        "--max-time", "8", "-A", "Mozilla/5.0", url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    dt = round(time.time() - t0, 1)
    out = (r.stdout or "").strip()
    ok = "✅" if (r.returncode == 0 and out and not out.startswith("000")) else "❌"
    print(f"  {ok} {name:<12} DNS {str(ip):<18}({ms}ms)  curl={r.returncode} [{out}] {dt}s")
