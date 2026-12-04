# -*- coding: utf-8 -*-
"""尺子自检（_test_loss.py，2026-10-18）—— 先用合成数据证明 loss.py 量得对，再上活图。

三组合成：
  ① 边：故意造“successes 越多、边长越短”的数据，尺子必须报 b<0、R² 高；
  ② 检索：造 4 张卡，问一张，正确卡必须排第 1；
  ③ 邻居：造两个内容簇，A-B/A-C 同簇、D-E/D-F 同簇，AUC 必须高。
全部临时图，不碰活图。
"""
import os
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from relay_cognition import RelayCognition          # noqa: E402
from semantic_eye import SemanticEye                 # noqa: E402
import loss                                          # noqa: E402
import selfanswer                                    # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


tmp = tempfile.mkdtemp(prefix="loss_test_")


def new_graph(name):
    eye = SemanticEye(mode="idf")
    g = RelayCognition(os.path.join(tmp, name + ".json"), eye=eye)
    return g, eye


# ---------- ① 边 ----------
print("=== ① 边：合成“帮上忙的边更短” ===")
g, eye = new_graph("edges")
a = g.add_node("甲", tags=["测试"], source="对话")
b = g.add_node("乙", tags=["测试"], source="对话")
for s in range(1, 11):
    for _ in range(3):
        e = g.add_edge(a, b, length=round(1.0 - 0.05 * s, 3))
        g.edges[e]["successes"] = s
for _ in range(30):
    e = g.add_edge(a, b, length=1.2)
    g.edges[e]["successes"] = 0
em = loss.edge_metrics(g)
s = em["success"]
check("样本够时给出拟合", s is not None, str(s))
if s:
    check("斜率 b<0", s["b"] < -0.02, f"b={s['b']:.3f}")
    check("R² 高", s["r2"] > 0.8, f"R2={s['r2']:.3f}")
    check("有 success 的边更短", s["mean_pos"] < s["mean_zero"],
          f"{s['mean_pos']:.2f} vs {s['mean_zero']:.2f}")
check("无 success 的边数对", em["n_zero"] == 30, str(em["n_zero"]))

# 样本不足时必须明说“先不下结论”
g2, _eye = new_graph("few")
c = g2.add_node("丙", tags=["测试"], source="对话")
d = g2.add_node("丁", tags=["测试"], source="对话")
for i in range(5):
    e = g2.add_edge(c, d, length=0.5)
    g2.edges[e]["successes"] = i + 1
check("样本<10 不拟合", loss.edge_metrics(g2)["success"] is None)

# ---------- ② 检索 ----------
print("\n=== ② 检索：正确卡必须排第 1 ===")
g3, _eye = new_graph("cards")
texts = ["缓存失效靠指纹判断。", "句库只吃经历节点。", "中继器会退休。", "importance 低了会休眠。"]
for t in texts:
    nid = g3.add_node(t, tags=["教学", "自述"], source="见闻")
    g3.nodes[nid]["importance"] = 0.3
g3.eye.fit([g3.node_text(i) for i in g3.content_nodes()])
cards = selfanswer.candidates(g3)
check("造出 4 张卡", len(cards) == 4, str(len(cards)))
rm = loss.retrieval_metrics(g3, cards, [("缓存什么时候作废？", ("失效", "指纹"))])
check("检索有结果", rm is not None)
if rm:
    check("Top1 命中", rm["top1"] == 1, str(rm))
    check("MRR=1", abs(rm["mrr"] - 1.0) < 1e-9, str(rm["mrr"]))

# ---------- ③ 邻居 ----------
print("\n=== ③ 邻居：同簇文本应该被排到前面 ===")
g4, _eye = new_graph("nbr")
names = ["吉他音色很好听", "吉他的音色真不错", "木吉他音色温暖",
         "电吉他音色明亮", "吉他弦音色干净", "这把吉他音色好",
         "会计报表要核对", "财务报表很繁琐", "会计做账很辛苦",
         "报表数字要准确", "财务对账要仔细", "会计凭证要保存"]
ids = [g4.add_node(n, tags=["测试"], source="对话") for n in names]
for base in (0, 6):                                  # 两个簇各自连成团（簇内全是邻居，簇外全不是）
    for i in range(6):
        for j in range(i + 1, 6):
            g4.add_edge(ids[base + i], ids[base + j], length=0.6)
g4.eye.fit([g4.node_text(i) for i in g4.content_nodes()])
nm = loss.neighbor_metrics(g4, sample=6, seed=1)
check("邻居有结果", nm is not None)
if nm:
    check("AUC 高（同簇可被文本认出来）", nm["auc"] >= 0.8, f"AUC={nm['auc']:.3f}")
    check("正例百分位 < 50%", nm["percentile"] < 0.5, f"{nm['percentile']:.2%}")

print("\n" + "=" * 42)
print(f"尺子自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if FAIL else 0)
