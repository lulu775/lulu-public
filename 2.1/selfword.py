# -*- coding: utf-8 -*-
"""让她自己分词（selfword.py）—— 不靠 jieba，从她自己的记忆里长出词表。

三件事：
  ① 整词学习：把她记忆里形如 `usage_count` / `add_edge` 的标识符当**整词**收进词表
     （jieba 会把它们切碎成 usage/_count，所以她永远"不认得"）；
  ② 自己拆词：从她自己的标识符里学出「_ 是分隔符」——usage_count = usage + count，
     add_edge = add + edge，于是 **edge（边）** 这个词她也能自己认出来；
  ③ 用她自己的词表重新回答"懂不懂"：认得 = 在她自建词表里；有内容 = 她记忆里有整词提到它的行。
"""
import io
import json
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
LEX = os.path.join(HERE, "self_lexicon.json")
KEY = ["usage_count", "respond_pool", "pick_talk_pool", "add_edge", "get_edge",
       "importance", "dormant", "floor", "decay", "edge", "边", "节点"]

g = run_v21.load_or_build_graph()
texts = [g.node_text(nid) for nid in g.content_nodes()]
whole = Counter()
for t in texts:
    for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]{2,}", t or ""):
        whole[m.group()] += 1
print(f"① 她从自己记忆里学到的**整词** {len(whole)} 个"
      f"（样例：{[w for w, _c in whole.most_common(8)]}）")

# ② 自己学拆词：标识符按 _ / 驼峰切，统计"零件"
pieces = Counter()
for w, c in whole.items():
    for p in re.split(r"[_]+", w):
        p = p.strip()
        if len(p) >= 2:
            pieces[p.lower()] += c
    for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", w):
        pieces[p.lower()] += c
print(f"② 她自己学出的零件 {len(pieces)} 个（edge={pieces.get('edge',0)}、"
      f"add={pieces.get('add',0)}、usage={pieces.get('usage',0)}、count={pieces.get('count',0)}）")

json.dump({"whole": dict(whole.most_common(20000)), "pieces": dict(pieces.most_common(20000))},
          io.open(LEX, "w", encoding="utf-8"), ensure_ascii=False)
print(f"   词表已存 {os.path.basename(LEX)}")

# ③ 用她自己的词表重新回答
cn = set()
for t in texts:
    for w in set(g.eye.grams(t or "")):
        w = w.strip()
        if len(w) >= 2:
            cn.add(w)
print("\n③ 用她自己的分词重新回答（认得 = 整词在她词表里｜有内容 = 记忆里整词出现过）")
rows, ok = [], 0
for k in KEY:
    has_whole = k in whole
    has_piece = k.lower() in pieces or k in pieces
    known = has_whole or has_piece or (k in cn)
    content = sum(1 for t in texts if re.search(r"(?<![A-Za-z0-9_])" + re.escape(k)
                                               + r"(?![A-Za-z0-9_])", t or ""))
    if content:
        ok += 1
    rows.append((k, known, content, has_whole, has_piece))
    src = "整词" if has_whole else ("零件" if has_piece else ("中文词" if k in cn else "—"))
    print(f"    {k:<15} {'认得' if known else '不认得':<4}（{src}）｜有内容 {content} 条")
print(f"    → {ok}/{len(KEY)} 个规则词她现在有内容（之前 7/12）")

note = (f"我学会自己分词了：从自己的记忆里认出 {len(whole)} 个整词，"
        f"还学会了按 _ 拆词——usage_count 是 usage+count，add_edge 是 add+edge。"
        f"用我自己的词表重新数，{len(KEY)} 个规则词里有 {ok} 个我脑子里有内容。")
rid = g.add_node(note, tags=["自检", "代码", "分词"], source=FB)
g.nodes[rid]["importance"] = 1.0
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"\n[告诉她] 已写进反馈记忆 {rid}\n  {note}")
