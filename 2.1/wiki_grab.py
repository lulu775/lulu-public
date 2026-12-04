# -*- coding: utf-8 -*-
"""取中文维基摘要并喂给她（wiki_grab.py）。

两条路都试（REST 摘要 / action API），每个词单独报错，把故障类型说清楚：
  DNS 解析失败 → 你那边改 hosts/代理
  TCP/TLS 超时 → 网络层被拦，需要代理
取到就存 corpus/science/<词>.txt；然后 --feed 把这些文件拆句入库、让她读、重测学科表。

用法：
  python wiki_grab.py                     # 只下载 + 报错诊断
  python wiki_grab.py --feed              # 下载（能下的）+ 入库 + 读 + 重测
  python wiki_grab.py --feed --local-only # 只处理 corpus/science 里已有文件（网络不通时用）
"""
import io
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
TERMS = ["方程", "导数", "拓扑", "定理", "数列", "力", "熵", "动量", "磁场", "量子力学",
         "相对论", "光速", "波", "频率", "压强", "化学键", "化合物", "酸碱", "氧化", "溶液",
         "函数", "概率", "统计", "细胞", "基因", "DNA", "蛋白质", "进化", "恒星", "行星",
         "星系", "黑洞", "宇宙", "引力波"]
UA = {"User-Agent": "Mozilla/5.0 (dsh learning corpus)"}
DIR = "corpus/science"


def fetch(term):
    """返回 (文本, 说明)。两条路都试。"""
    enc = urllib.parse.quote(term)
    urls = [
        f"https://zh.wikipedia.org/api/rest_v1/page/summary/{enc}",
        f"https://zh.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
        f"&format=json&redirects=1&titles={enc}",
    ]
    last = ""
    for u in urls:
        for attempt in (1, 2):
            try:
                req = urllib.request.Request(u, headers=UA)
                raw = urllib.request.urlopen(req, timeout=15).read().decode("utf-8")
                if "rest_v1" in u:
                    t = (json.loads(raw).get("extract") or "").strip()
                else:
                    pages = json.loads(raw).get("query", {}).get("pages", {})
                    t = next((p.get("extract") or "" for p in pages.values()), "").strip()
                if t:
                    return t, "ok"
                last = "空文本"
            except Exception as e:                    # noqa: BLE001
                last = f"{type(e).__name__}: {str(e)[:50]}"
            time.sleep(1)
    return "", last


def diag():
    try:
        ip = socket.gethostbyname("zh.wikipedia.org")
        print(f"[诊断] DNS zh.wikipedia.org → {ip}")
    except Exception as e:                            # noqa: BLE001
        print(f"[诊断] DNS 失败：{type(e).__name__} {e}（改 hosts 或代理）")
        return
    s = socket.socket()
    s.settimeout(6)
    try:
        s.connect((ip, 443))
        print("[诊断] TCP 443 可连（那就是 TLS/被 RST，或需要代理）")
    except Exception as e:                            # noqa: BLE001
        print(f"[诊断] TCP 443 连不上：{type(e).__name__}（网络层被拦）")
    finally:
        s.close()


def main():
    os.makedirs(DIR, exist_ok=True)
    if "--local-only" not in sys.argv:
        diag()
        ok, fail = [], []
        for t in TERMS:
            p = os.path.join(DIR, f"{t}.txt")
            if os.path.exists(p) and os.path.getsize(p) > 50:
                ok.append(t)
                continue
            txt, why = fetch(t)
            if txt:
                io.open(p, "w", encoding="utf-8").write(txt)
                ok.append(t)
                print(f"  ✓ {t}（{len(txt)} 字）")
            else:
                fail.append((t, why))
                print(f"  ✗ {t}：{why}")
        print(f"\n下载：成功 {len(ok)}｜失败 {len(fail)}")
        if fail:
            print("  失败原因示例：", fail[:3])
    if "--feed" not in sys.argv:
        return

    files = sorted(f for f in os.listdir(DIR) if f.endswith(".txt")) if os.path.isdir(DIR) else []
    if not files:
        print("\n没有现成的科学语料可喂。把 txt 丢进 corpus/science/ 再跑 --feed --local-only")
        return
    g = run_v21.load_or_build_graph()
    have = {(x.get("name") or "").strip() for x in g.nodes.values()}
    cname = {}
    for nid, x in g.nodes.items():
        if x.get("source") in ("pretrained", "概念", "词组"):
            cname.setdefault((x.get("name") or "").strip(), nid)
    added = newc = 0
    for fn in files:
        term = fn[:-4]
        txt = io.open(os.path.join(DIR, fn), encoding="utf-8", errors="replace").read()
        if term not in cname:
            cid = g.add_node(term, tags=["科学"], source="概念")
            g.nodes[cid]["importance"] = 0.2
            cname[term] = cid
            newc += 1
        cid = cname[term]
        for s in re.split(r"[。！？；\n]+", txt):
            s = " ".join(s.split())
            if not (8 <= len(s) <= 100) or s in have:
                continue
            kid = g.add_node(s, tags=[term], source=WORLD)
            g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
            g.add_edge(kid, cid, length=0.7)
            have.add(s)
            added += 1
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    print(f"\n[入库] 词 {len(files)} 个｜新概念 {newc}｜新知识 {added} 条")

    subprocess.run([sys.executable, "intake.py", "--rounds", "6"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
    print("[读] 读完 6 轮，重测学科表：")
    r = subprocess.run([sys.executable, "science_gap.py"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    for ln in r.stdout.splitlines():
        if any(k in ln for k in ("学科", "数学", "物理", "化学", "生物", "天文", "统计", "合计")):
            print("   " + ln.strip())
    b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
    print(f"[基线] FAIL {m.group(2) if m else '?'}｜图 {len(g.nodes)}/{len(g.edges)}")


if __name__ == "__main__":
    main()
