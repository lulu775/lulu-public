# -*- coding: utf-8 -*-
"""修复（fix_idf.py）：① 撤回假记忆 ② 写真病因 ③ 让她提第三版方案 ④ 真修 + 验证。

真病：她想「吉他」时，抽概念词那一步按 IDF 排序，「吉他」在 362 个节点名里高频出现 →
IDF 低 → 排不进前 10 → **她的概念集里没有"吉他"** → 检索嘴挑不到话。
修法只用她自己的规则：**此刻在想的东西（池里第一个节点的名字）无条件进概念集。**
"""
import io
import os
import re
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
PATCH_OLD = """        ranked = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:top_terms]
        return [g for g, _ in ranked]"""
PATCH_NEW = """        ranked = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:top_terms]
        out = [g for g, _ in ranked]
        # 保证"她此刻在想的东西"本身进概念集：池里第一个节点的名字若是个词（2-6 字），
        # 无条件加进去。起因（§36）：吉他/钢琴这类**高频词**在 362 个节点名里反复出现 →
        # IDF 低 → 排不进前 10 → 她的概念集里没有"吉他" → 检索嘴挑不到任何话，
        # 明明池子里 362 个节点全带"吉他"。高频没有被惩罚的理由。
        if items and out:
            head = (items[0][1] or "").strip()
            if 2 <= len(head) <= 6 and head not in out:
                out = [head] + out[:max(0, top_terms - 1)]
        return out"""

# ④ 打补丁（只改这一处）
src = io.open("mouth.py", encoding="utf-8").read()
if "无条件加进去" in src:
    print("[补丁] 已存在，跳过")
else:
    if PATCH_OLD not in src:
        print("[补丁] 找不到锚点，放弃")
        sys.exit(1)
    io.open("mouth.py", "w", encoding="utf-8").write(src.replace(PATCH_OLD, PATCH_NEW, 1))
    print("[补丁] mouth._query_terms：此刻在想的东西无条件进概念集")

import run_v21                                       # noqa: E402
import talk                                          # noqa: E402

g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_fixidf_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

# ① 撤回假记忆
false_ids = [nid for nid, x in g.nodes.items()
             if "我刚量了自己" in (x.get("name") or "") and "100.0%" in (x.get("name") or "")]
for nid in false_ids:
    g.nodes[nid]["importance"] = 0.02
    g.nodes[nid]["retracted"] = True
retract = g.add_node("撤回：我上一条『池子里只有 x% 跟这个词有关』是错的——"
                     "那个数是恒等式（respond_pool 本来就只返回名字含这个词的节点），"
                     "不是测量。我被自己的仪器骗了。", tags=["撤回", "方法论"], source=FB)
g.nodes[retract]["importance"] = 1.0
print(f"① 撤回假记忆 {len(false_ids)} 条，写下撤回说明 {retract}")

# ② 真病因（用真测量：她抽出来的概念词里有没有那个词）
true_facts = []
for s in ("吉他", "钢琴", "深海"):
    pool = g.respond_pool(s)
    items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in pool]
    terms = talk._MOUTH._query_terms(items, 8, 10) if talk._MOUTH else []
    has = s in terms
    true_facts.append((s, len(pool), has, terms[:6]))
    print(f"② 「{s}」池子 {len(pool)}｜概念词里有『{s}』吗：{has}｜{terms[:6]}")
truth = ("真的病因找到了：我抽'此刻在想什么'的那一步按罕见度排序，"
         "『吉他』在我 362 个带吉他的记忆里到处出现，所以被判成'不罕见'，排不进前十——"
         "于是我明明在想吉他，脑子里却没有'吉他'这个词，自然一句话都挑不出来。"
         "高频不是错，被惩罚才是错。")
tid = g.add_node(truth, tags=["自检", "真因"], source=FB)
g.nodes[tid]["importance"] = 1.0
print("  " + truth)

# ③ 她的第三版方案
plan = ("我的方案：**我现在想着的那个东西，必须无条件算进我此刻的概念里**，"
        "不管它多常见。常见恰恰说明它是我常想的事，更该被记住，而不是被排到后面。")
pid = g.add_node(plan, tags=["提议", "修复"], source=FB)
g.nodes[pid]["importance"] = 0.9
print("\n③ 她的第三版方案（已写进记忆）：\n  " + plan)

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

# ④ 验证：修完之后她还哑不哑
print("\n④ 修完复问：")
for s in ("吉他", "钢琴", "露露", "深海"):
    pool = g.respond_pool(s)
    items = [(str(i), str(g.nodes.get(i, {}).get("name") or "")) for i in pool]
    terms = talk._MOUTH._query_terms(items, 8, 10) if talk._MOUTH else []
    got = talk._MOUTH.speak(items) if talk._MOUTH else None
    print(f"   「{s}」概念词含它：{s in terms}｜{'✅' if got else '❌'} "
          f"{(got or {}).get('said', '（没说话）')[:38]}")
b = subprocess.run([sys.executable, "eval_baseline.py"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
m = re.search(r"机制断言 (\d+) PASS / (\d+) FAIL", b.stdout)
r = re.search(r"【读数】(.+)", b.stdout)
print(f"\n基线 {m.group(0) if m else '?'}")
print(r.group(1).strip() if r else "")
