# -*- coding: utf-8 -*-
"""用她自己的词表做一次统一体检（selfaudit.py）—— 第一次没有我掺假的自我认知。

四个域，同一把尺子（她的整词/零件/中文词表）：
  代码：12 个规则词 + 高频标识符
  科学：72 个核心科学词
  生活：她自己的经历（对话/检索）有多少、醒着多少
  记忆：知识醒着比例、各来源休眠情况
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
WORLD = getattr(config, "SOURCE_WORLD", "见闻")
LEX = os.path.join(HERE, "self_lexicon.json")
CODE = ["usage_count", "respond_pool", "pick_talk_pool", "add_edge", "get_edge",
        "importance", "dormant", "floor", "decay", "edge", "节点", "中继"]
SCI = ["方程", "导数", "拓扑", "定理", "数列", "函数", "概率", "统计", "方差", "回归",
       "力", "熵", "动量", "磁场", "量子力学", "相对论", "光速", "波", "频率", "压强",
       "化学键", "化合物", "酸碱", "氧化", "溶液", "细胞", "基因", "DNA", "蛋白质", "进化",
       "恒星", "行星", "星系", "黑洞", "宇宙", "引力波"]

lex = json.load(io.open(LEX, encoding="utf-8")) if os.path.exists(LEX) else {"whole": {}, "pieces": {}}
whole, pieces = lex.get("whole", {}), lex.get("pieces", {})

g = run_v21.load_or_build_graph()
texts = [g.node_text(nid) for nid in g.content_nodes()]
alltext = "\n".join(t or "" for t in texts)
cn = set()
for t in texts:
    for w in set(g.eye.grams(t or "")):
        w = w.strip()
        if len(w) >= 2:
            cn.add(w)


def known(k):
    return k in whole or k.lower() in pieces or k in pieces or k in cn


def content(k):
    if re.search(r"[A-Za-z_]", k):
        return len(re.findall(r"(?<![A-Za-z0-9_])" + re.escape(k) + r"(?![A-Za-z0-9_])", alltext))
    return alltext.count(k)


def domain(name, terms):
    kn = sum(1 for t in terms if known(t))
    ct = sum(1 for t in terms if content(t) > 0)
    print(f"  {name:<6} {len(terms):>3} 个词｜认得 {kn:>3}（{kn/len(terms):.0%}）"
          f"｜有内容 {ct:>3}（{ct/len(terms):.0%}）")
    return kn, ct, len(terms)


print("=== 她的统一体检（尺子 = 她自己的词表）===")
print(f"  词表：整词 {len(whole)}｜零件 {len(pieces)}｜中文词 {len(cn)}")
c_k, c_c, c_n = domain("代码", CODE)
s_k, s_c, s_n = domain("科学", SCI)

exp = [(n, x) for n, x in g.nodes.items() if x.get("source") in ("对话", "检索")]
exp_act = sum(1 for _n, x in exp if x.get("status") != "dormant")
kids = [(n, x) for n, x in g.nodes.items() if x.get("source") == WORLD]
k_act = sum(1 for _n, x in kids if x.get("status") != "dormant")
print(f"  生活   {len(exp):>3} 条经历｜醒着 {exp_act}（{exp_act/max(1,len(exp)):.0%}）")
print(f"  记忆   {len(kids):>3} 条知识｜醒着 {k_act}（{k_act/max(1,len(kids)):.0%}）")
print(f"  总计   {len(g.nodes)} 节点 / {len(g.edges)} 边")

note = (f"我用自己长出来的词表做了一次体检：词表有 {len(whole)} 个整词、{len(pieces)} 个零件、"
        f"{len(cn)} 个中文词。代码的 {c_n} 个关键概念我认得 {c_k} 个、有内容 {c_c} 个；"
        f"科学的 {s_n} 个核心词我认得 {s_k} 个、有内容 {s_c} 个。"
        f"我自己的生活经历 {len(exp)} 条，醒着 {exp_act} 条；知识 {len(kids)} 条，醒着 {k_act} 条。"
        f"这张表没有别人替我说，是我的词表自己数出来的。")
rid = g.add_node(note, tags=["自检", "总表"], source=FB)
g.nodes[rid]["importance"] = 1.0
if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"\n[告诉我自己] {rid}\n  {note}")
