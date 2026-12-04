# -*- coding: utf-8 -*-
"""从国内可直连的镜像取中文维基摘要（hfmirror_grab.py）。
路径：hf-mirror.com（HuggingFace 国内镜像）→ 列文件 → 下最小的数据文件 → 抽 34 个词的摘要 → 转简体。
如果镜像也不通，就把报错原样打出来（DNS / TCP / HTTP 码），你那边好判断。
"""
import io, json, os, sys, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
UA = {"User-Agent": "Mozilla/5.0"}
TERMS = ["方程", "导数", "拓扑", "定理", "数列", "力", "熵", "动量", "磁场", "量子力学",
         "相对论", "光速", "波", "频率", "压强", "化学键", "化合物", "酸碱", "氧化", "溶液",
         "函数", "概率", "统计", "细胞", "基因", "DNA", "蛋白质", "进化", "恒星", "行星",
         "星系", "黑洞", "宇宙", "引力波"]
CANDIDATES = ["zetavg/wikipedia_random_page_summaries_zh_tw_100k",
              "yuhuanstudio/wikipedia-zh",
              "fjcanyue/wikipedia-zh-cn"]
MIRRORS = ["https://hf-mirror.com", "https://huggingface.co"]
DIR = "corpus/science"
os.makedirs(DIR, exist_ok=True)


def get(url, timeout=20):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def main():
    base = None
    for m in MIRRORS:
        try:
            get(m + "/api/datasets/" + CANDIDATES[0], 12)
            base = m
            print(f"[通] {m}")
            break
        except Exception as e:                        # noqa: BLE001
            print(f"[不通] {m} → {type(e).__name__}: {str(e)[:60]}")
    if base is None:
        print("镜像和官网都不通，需要你那边解决网络。")
        return

    got = None
    for ds in CANDIDATES:
        try:
            info = json.loads(get(f"{base}/api/datasets/{ds}"))
            files = [s["rfilename"] for s in info.get("siblings", [])]
            print(f"[{ds}] 文件 {len(files)} 个：{files[:6]}")
            data = [f for f in files if f.lower().endswith((".jsonl", ".json", ".csv", ".parquet"))]
            if data:
                got = (ds, data[0])
                break
        except Exception as e:                        # noqa: BLE001
            print(f"[{ds}] 列目录失败：{type(e).__name__}: {str(e)[:60]}")
    if not got:
        print("没找到可下的数据文件。")
        return
    ds, fn = got
    url = f"{base}/datasets/{ds}/resolve/main/{urllib.parse.quote(fn)}"
    print(f"[下载] {url}")
    try:
        raw = get(url, 120)
    except Exception as e:                            # noqa: BLE001
        print(f"[下载失败] {type(e).__name__}: {str(e)[:80]}")
        return
    p = os.path.join(DIR, "_wiki_raw" + os.path.splitext(fn)[1])
    io.open(p, "wb").write(raw)
    print(f"[下载成功] {len(raw)/1024/1024:.1f} MB → {p}")

    try:
        import opencc
        cc = opencc.OpenCC("t2s")
    except Exception:                                 # noqa: BLE001
        cc = None
    txt = raw.decode("utf-8", "replace")
    hit = 0
    for line in txt.splitlines():
        try:
            d = json.loads(line)
        except Exception:                             # noqa: BLE001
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
    print(f"[抽取] 命中并写出 {hit}/{len(TERMS)} 个词的摘要")
    if hit == 0:
        print("  抽样一行看结构：", txt[:200].replace("\n", " "))


if __name__ == "__main__":
    main()
