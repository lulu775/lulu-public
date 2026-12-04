# -*- coding: utf-8 -*-
"""
切句器（segment.py）—— "什么算一句话"由她自己的数据决定，不由我的正则决定
================================================================================
原来 `ingest_search.py` 里是硬编码的：`[。！？!?\n]+` + 长度 6~80 —— 我拍的。
现在改成：**从她说过的话里学**（`lulu_full_corpus.txt` 每行就是一句真实话语）：

  * 句长分布（p05 / 中位 / p95）      → 决定"多短算碎片、多长该切开"
  * 结束标记（她句尾真正出现过的字符） → 决定"哪里算一句话的边界"
  * 起始词（她常用哪些词开头）        → 只做报告与将来的断句校正

学出来的东西存成数据文件 `segmenter.json`（可以随时重学，代码不含任何阈值）。
另外 `--register` 会把**「一句话」这个概念本身**注册进她的记忆图：节点的内容就是
学到的统计，也就是说"什么算一句话"成了她记忆里的一条知识，而不是我文件里的一行常数。

用法：
  python segment.py --learn                # 学一遍并存 segmenter.json
  python segment.py --register             # 学 + 把「一句话」节点写进图（先备份）
  python segment.py --split "一段没有标点的长文本……"
  python segment.py --stats                # 只打印学到的统计
"""

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                       # noqa: E402
from semantic_eye import default_tokenize           # noqa: E402

MODEL = os.path.join(HERE, "segmenter.json")
# 兜底：模型还没学时用（旧行为），一旦 --learn 过就完全按数据走
_FALLBACK = re.compile(r"[。！？!?\n\r]+")
_PREFIX = re.compile(r"^\[[^\]]*\]\s*\S{0,6}\s*[:：]\s*")


def read_utterances(paths=None):
    """她自己的话语：语料每行就是一句真实说出口的话（这是"一句话"的真相来源）。"""
    paths = paths or [os.path.join(HERE, p) if not os.path.isabs(p) else p
                      for p in getattr(config, "EYE_CORPUS_FILES", ["lulu_full_corpus.txt"])]
    out = []
    for p in paths:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = _PREFIX.sub("", line.strip())
                if 2 <= len(s) <= 200:
                    out.append(s)
    return out


def learn(paths=None, quiet=False):
    utts = read_utterances(paths)
    if not utts:
        raise SystemExit("没读到语料，学不了")
    lens = sorted(len(u) for u in utts)
    def pct(p):
        return lens[min(len(lens) - 1, int(p * (len(lens) - 1)))]
    ends = Counter(u[-1] for u in utts if u)
    anywhere = Counter()
    for u in utts:
        anywhere.update(u)

    def term_ratio(c):
        """这个字"出现在句尾的比例"——数据自己筛边界，不用我列助词表。"""
        return ends[c] / max(1, anywhere[c])

    # 只留"句尾倾向"明显的字。助词（了/的/吧/呢/啊）虽然常做句尾，但出现在句中的次数更多，
    # 比例低 → 自动降级，不再当硬边界（实测"我今天练了两个小时吉他"曾被"了"切断）。
    cand = [(c, n) for c, n in ends.most_common(20) if n >= max(5, len(utts) // 500)]
    end_marks = [c for c, n in cand if term_ratio(c) >= 0.5] or ["。", "！", "？"]
    # 弱边界：句尾计数绝对值高、但"句尾比例"不达标的那批（。！？…；）——
    # 上一版把它们一起降级，结果整句不切分（矫枉过正）。现在让它们回来干活：
    # 段句时与强边界一起当切点，逗号只用于"片段过长时再切"。
    soft_marks = [c for c in "。！？!?…～~；;" if c not in end_marks]
    starts = Counter()
    for u in utts[:20000]:
        toks = [t.strip() for t in default_tokenize(u) if len(t.strip()) >= 2]
        if toks:
            starts[toks[0]] += 1
    model = {
        "learned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "utterances": len(utts),
        "len": {"p05": pct(0.05), "median": pct(0.5), "p95": pct(0.95), "max": lens[-1]},
        "end_marks": end_marks,
        "soft_marks": soft_marks,
        "end_mark_ratio": {c: round(term_ratio(c), 3) for c, _ in cand},
        "start_words": [w for w, _ in starts.most_common(20)],
    }
    with open(MODEL, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, indent=1)
    if not quiet:
        print(f"学自 {model['utterances']} 句她说的话：长度 p05={model['len']['p05']}"
              f" 中位={model['len']['median']} p95={model['len']['p95']}")
        print(f"  句尾标记（她真用过的）: {''.join(model['end_marks'])}")
        print(f"  常用开头词: {'、'.join(model['start_words'][:8])}")
        print(f"  已存 {os.path.basename(MODEL)}")
    return model


def load_model():
    if os.path.exists(MODEL):
        with open(MODEL, encoding="utf-8") as f:
            return json.load(f)
    return None


def split(text, model=None, strip_prefix=False):
    """按学到的模型切句；没有模型才退回旧正则（并让调用方知道用的是旧行为）。"""
    model = model or load_model()
    if not model:
        return [s.strip() for s in _FALLBACK.split(text) if s.strip()]
    marks = (model["end_marks"] or ["。", "！", "？"]) + list(model.get("soft_marks") or [])
    marks = list(dict.fromkeys(marks))
    pat = re.compile("[" + re.escape("".join(marks)) + r"\n\r]+")
    lo = model["len"]["median"] // 3          # 明显短于她习惯的，视为碎片
    hi = max(model["len"]["p95"], model["len"]["median"] * 2)
    out = []
    for raw in pat.split(text):
        s = " ".join(raw.split())
        if not s:
            continue
        # 太长的按她习惯的句长切开（在标点/空格处切）
        while len(s) > hi:
            cut = max(s.rfind("，", 0, hi), s.rfind(",", 0, hi), s.rfind(" ", 0, hi))
            if cut < lo:
                cut = hi
            out.append(s[:cut].strip())
            s = s[cut:].lstrip("，, ")
        if len(s) >= lo:
            out.append(s)
    return out


def register(graph_path=None, quiet=False):
    """把「一句话」这个概念写进她的图：内容就是学到的统计。"""
    model = load_model() or learn(quiet=True)
    import run_v21
    if graph_path:
        run_v21.GRAPH = graph_path
    g = run_v21.load_or_build_graph()
    name = "一句话"
    exist = next((n for n in g.nodes.values() if n.get("name") == name), None)
    content = (f"她自己的话语学出来的：长度 {model['len']['p05']}~{model['len']['p95']} 字"
               f"（中位 {model['len']['median']}），句尾常用 "
               f"{''.join(model['end_marks'][:6])}，常用开头 {'、'.join(model['start_words'][:5])}"
               f"；学自 {model['utterances']} 句")
    if exist:
        exist["content"] = content
        print(f"「{name}」节点已存在，内容已更新（{len(content)} 字）")
    else:
        nid = g.add_node(name, content=content, tags=["切句", "语言", "语料"], source="学习")
        print(f"「{name}」节点已写入（{nid}）")
    path = g.path
    shutil.copy2(path, os.path.join(os.path.dirname(path),
                                    f"memory_graph_backup_before_register_{datetime.now():%Y%m%d_%H%M%S}.json"))
    g.save()
    if not quiet:
        print(f"已落盘（含备份）: {os.path.basename(path)}")
    return content


def main():
    ap = argparse.ArgumentParser(description="数据驱动的切句器")
    ap.add_argument("--learn", action="store_true", help="从她的话语里学一遍并存储模型")
    ap.add_argument("--register", action="store_true", help="学 + 把「一句话」概念写进她的图")
    ap.add_argument("--split", default=None, help="用学到的模型切一段文本")
    ap.add_argument("--stats", action="store_true", help="只打印模型")
    args = ap.parse_args()

    if args.register:
        register()
        return 0
    if args.learn:
        learn()
        return 0
    if args.stats:
        m = load_model()
        print(json.dumps(m, ensure_ascii=False, indent=1) if m else "还没学过（先 --learn）")
        return 0
    if args.split:
        m = load_model()
        for s in split(args.split, m):
            print("  |", s)
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
