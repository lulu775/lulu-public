# -*- coding: utf-8 -*-
"""
语料转换器（corpus_convert.py）—— 把各种格式的外部语料转成"一行一句"
==========================================================================
外部语料格式五花八门（JSON / SQL insert / 纯文本 / conv 块），转换这一步不该
每次现写内联脚本（PowerShell 的引号规则已经坑了两次）。这里统一处理：

  * .json        递归取所有字符串
  * .sql / insert 正则取引号里的中文串
  * 其它（.txt/.tsv/.conv）按行取，conv 格式自动去掉 M/E 前缀与 / 分隔符

只输出：含中文、长度 4~80、去重后的句子。转换完**必须再过 corpus_gate.py**。

用法：
  python corpus_convert.py --in corpus/ext --out corpus/ext_all.txt
  python corpus_convert.py --in corpus/xx.tsv --out corpus/xx.txt --max 200000
"""

import argparse
import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
CJK = re.compile(r"[\u4e00-\u9fff]")
QUOTED = re.compile(r"['\"]([^'\"]{4,80})['\"]")


def walk_strings(obj, out):
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            walk_strings(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            walk_strings(v, out)


def read_text(path):
    """编码探测：先 UTF-8 严格读，失败再 GB18030（中文老语料常见）。
    教训：小黄鸡 .conv 是旧编码，utf-8+replace 会读出"寰堟槑"这类乱码，
    它们本身是合法汉字，闸门拦不住——所以必须在"读"这一步就正确。"""
    data = open(path, "rb").read()
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def from_file(path):
    try:
        raw = read_text(path)
    except OSError:
        return []
    low = raw[:2000].lower()
    # JSON
    if path.lower().endswith(".json") or raw.lstrip()[:1] in "[{":
        try:
            buf = []
            walk_strings(json.loads(raw), buf)
            if buf:
                return buf
        except Exception:
            pass
    # SQL / insert
    if "insert" in low or "values" in low:
        return QUOTED.findall(raw)
    # conv 块：M 词/词/词 ... E
    lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or s == "E":
            continue
        if s.startswith("M "):
            s = "".join(s[2:].split("/"))
        lines.append(s)
    return lines


def main():
    ap = argparse.ArgumentParser(description="外部语料 → 一行一句")
    ap.add_argument("--in", dest="src", required=True, help="目录或文件")
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--max", type=int, default=300000, help="最多输出多少句")
    args = ap.parse_args()

    files = []
    if os.path.isdir(args.src):
        for root, _d, fs in os.walk(args.src):
            files += [os.path.join(root, f) for f in fs]
    else:
        files = [args.src]

    seen, kept, n = set(), [], 0
    for p in sorted(files):
        for s in from_file(p):
            s = " ".join(str(s).split())
            if not (4 <= len(s) <= 80) or not CJK.search(s):
                continue
            n += 1
            if s in seen:
                continue
            seen.add(s)
            kept.append(s)
            if len(kept) >= args.max:
                break
        if len(kept) >= args.max:
            break

    io.open(args.dst, "w", encoding="utf-8").write("\n".join(kept) + "\n")
    print(f"读了 {len(files)} 个文件 → 候选 {n} 行 → 去重后写出 {len(kept)} 句")
    print(f"  {args.dst}")
    print("  下一步：python corpus_gate.py --in <这个文件> --out <干净文件> --sample 20")
    return 0


if __name__ == "__main__":
    sys.exit(main())
