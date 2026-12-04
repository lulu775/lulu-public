# -*- coding: utf-8 -*-
"""
语料准入闸门（corpus_gate.py）—— 回流前的第一道关，必须过人眼
==========================================================================
为什么单独一个脚本：上一批小黄鸡把荤段子直接带进了她的嘴（基线里她说出
"小母狗…"），事后只能整批回滚。教训是**过滤和回流必须是两步**——
闸门这一步要能单独跑、单独看样本、单独留痕。

三道关：
  1. 内容得体性：起步黑名单（可覆盖 config.CORPUS_BLOCK_WORDS）
  2. 怪异性：无中文 / 标点过多 / 字符高度重复 / 长度越界（默认按她自己的句长分布）
  3. **人工抽样**：--sample N 随机打印 N 条通过的句子——这一步不许省

用法：
  python corpus_gate.py --in corpus/xiaohuangji_sent.txt --out corpus/xiaohuangji_clean.txt --sample 30
  python corpus_gate.py --in a.txt --stats          # 只看统计，不写文件
"""

import argparse
import json
import os
import random
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                       # noqa: E402

_DEFAULT_BAD = ("小母狗,母狗,骚,淫,嫖,妓,婊,屌,屄,阴茎,阴道,做爱,性交,裸照,约炮,开房,"
                "滚床单,上床,脱衣,强奸,轮奸,胸罩,内裤,避孕套,自慰,撸管,黄片,av女,"
                "操你,草你,日你,傻逼,煞笔,智障,废物,贱人,杂种,畜生,去死,恶心死")


def bad_words():
    raw = getattr(config, "CORPUS_BLOCK_WORDS", "") or _DEFAULT_BAD
    if isinstance(raw, (list, tuple)):
        return [w.strip() for w in raw if str(w).strip()]
    return [w.strip() for w in str(raw).split(",") if w.strip()]


def bounds():
    """长度上下限优先跟她自己的句长分布走（学在 segmenter.json 里）。"""
    try:
        import segment
        m = segment.load_model()
        if m:
            lo = max(2, m["len"]["median"] // 3)
            return lo, max(m["len"]["p95"], m["len"]["median"] * 2)
    except Exception:
        pass
    return 4, 60


def check(s, bad, lo, hi):
    if any(w in s for w in bad):
        return "黑名单"
    # 解码乱码：抓 PDF/二进制按 UTF-8 强解出来的东西。上一版漏了这个，
    # 结果 36MB 的 PDF 拆出来的垃圾行混进"干净语料"里（pass 率虚高）。
    if "\ufffd" in s:
        return "解码乱码"
    if not any("\u4e00" <= c <= "\u9fff" for c in s):
        return "无中文"
    cjk = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    if cjk < len(s) * 0.35:
        return "中文占比过低"
    punct = sum(1 for c in s if c in "，。！？、…～~；：!?,.;:（）()[]【】")
    if punct > len(s) * 0.5:
        return "标点过多"
    if len(set(s)) <= max(2, len(s) // 8):
        return "字符重复"
    if not (lo <= len(s) <= hi):
        return "长度越界"
    return ""


def main():
    ap = argparse.ArgumentParser(description="语料准入闸门")
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", default=None)
    ap.add_argument("--sample", type=int, default=0, help="随机打印多少条通过的句子（人眼过）")
    ap.add_argument("--stats", action="store_true", help="只看统计，不写文件")
    ap.add_argument("--report", default=None, help="统计存 json")
    args = ap.parse_args()

    bad, (lo, hi) = bad_words(), bounds()
    print(f"闸门：黑名单 {len(bad)} 词｜长度 {lo}~{hi}（来自她自己的句长分布）")

    kept, reject = [], Counter()
    seen = set()
    n = 0
    with open(args.src, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = " ".join(line.split())
            if not s:
                continue
            n += 1
            why = check(s, bad, lo, hi)
            if why:
                reject[why] += 1
                continue
            if s in seen:
                reject["重复"] += 1
                continue
            seen.add(s)
            kept.append(s)

    print(f"读入 {n} 行 → 通过 {len(kept)} 条（{len(kept) / max(1, n):.0%}）")
    for w, c in reject.most_common():
        print(f"  拦下 {w}: {c}")

    if args.sample:
        random.seed(7)
        print(f"\n--- 随机 {min(args.sample, len(kept))} 条（人眼过一遍再说要不要喂） ---")
        for s in random.sample(kept, min(args.sample, len(kept))):
            print("  ·", s[:70])

    if not args.stats and args.dst:
        with open(args.dst, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + "\n")
        print(f"\n已写出干净语料：{args.dst}（{len(kept)} 条）")
        print("下一步：python ingest_search.py --from <这个文件> --concept <概念> --max-per-concept 10 --apply")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump({"src": args.src, "read": n, "kept": len(kept),
                       "rejected": dict(reject)}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
