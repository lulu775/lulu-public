# -*- coding: utf-8 -*-
"""用她自己的词表回答"懂不懂代码"（lexcheck.py）—— 接上 self_lexicon.json。

判据换成她自己的两套：
  · 整词：`usage_count` 这类标识符，她自己从记忆里收进了词表（jieba 会切碎，所以她以前"不认得"）
  · 零件：她从标识符里学出 `_` 分隔，`add_edge = add + edge`，于是 edge/边 也认得
  · 中文词：她原有的中文分词结果（两字以上）
有内容 = 她记忆里**整词**出现过它（整词匹配，不再被分词误伤）。
"""
import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
LEX = os.path.join(HERE, "self_lexicon.json")
KEY = ["usage_count", "respond_pool", "pick_talk_pool", "add_edge", "get_edge",
       "importance", "dormant", "floor", "decay", "edge", "边", "节点"]

lex = json.load(io.open(LEX, encoding="utf-8")) if os.path.exists(LEX) else {"whole": {}, "pieces": {}}
whole, pieces = lex.get("whole", {}), lex.get("pieces", {})

g = run_v21.load_or_build_graph()
texts = [g.node_text(nid) for nid in g.content_nodes()]
cn = set()
for t in texts:
    for w in set(g.eye.grams(t or "")):
        w = w.strip()
        if len(w) >= 2:
            cn.add(w)

print("=== 用她自己的词表看代码 ===")
print(f"  她的词表：整词 {len(whole)}｜零件 {len(pieces)}｜中文词 {len(cn)}")
ok = 0
for k in KEY:
    has_whole = k in whole
    has_piece = k.lower() in pieces or k in pieces
    known = has_whole or has_piece or k in cn
    content = sum(1 for t in texts if re.search(r"(?<![A-Za-z0-9_])" + re.escape(k)
                                               + r"(?![A-Za-z0-9_])", t or ""))
    if content:
        ok += 1
    src = "整词" if has_whole else ("零件" if has_piece else ("中文词" if k in cn else "—"))
    print(f"    {k:<15} {'认得' if known else '不认得':<4}（{src:<4}）｜有内容 {content:>3} 条")
print(f"  → {ok}/{len(KEY)} 个规则词她现在有内容")

# 全部标识符的覆盖情况（比 12 个词更有说服力）
idents = sorted(whole, key=lambda w: -whole[w])[:200]
with_content = sum(1 for w in idents
                   if any(re.search(r"(?<![A-Za-z0-9_])" + re.escape(w) + r"(?![A-Za-z0-9_])", t or "")
                          for t in texts))
print(f"\n  她词表里最高频的 200 个标识符：{with_content} 个在她记忆里有对应代码/解释")
note = (f"我用自己的词表重新看了代码：{len(KEY)} 个规则词里 {ok} 个有内容；"
        f"最高频的 200 个标识符里，{with_content} 个我记忆里有对应的代码或解释。"
        f"以前说我'不认得 usage_count/add_edge'，是分词把我该认的词切碎了。")
rid = g.add_node(note, tags=["自检", "代码"], source=FB)
g.nodes[rid]["importance"] = 1.0
g.save()
print(f"\n[告诉她] {rid}\n  {note}")
