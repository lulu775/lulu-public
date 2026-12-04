# -*- coding: utf-8 -*-
"""嘴的专项回归（_test_mouth.py）—— 命令 / 碎片 / 休眠 / 来源 / 词性 / 近分随机。

全部在临时目录里跑：不碰活图、不写 mouth_history、不联网。
判据都是"机制断言"，不是"她说了什么好听的话"。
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
from mouth import RetrievalMouth                     # noqa: E402
import run_v21                                       # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


tmp = tempfile.mkdtemp(prefix="mouth_test_")
path = os.path.join(tmp, "g.json")


def build_graph():
    import uuid
    eye = SemanticEye(mode="idf")
    # 每次用新文件：同路径会读到上一次建好的节点，测试就串了（第一版就踩了这个）
    g = RelayCognition(os.path.join(tmp, f"g_{uuid.uuid4().hex[:8]}.json"), eye=eye)

    def add(name, tags, src="对话", imp=1.0, status="active"):
        nid = g.add_node(name, tags=tags, source=src)
        g.nodes[nid]["importance"] = imp
        g.nodes[nid]["status"] = status
        return nid

    ids = {
        "own1": add("你知道泰勒吉他吗", ["对话", "我"]),
        "own2": add("吉他就是一切", ["对话", "我"]),
        "own3": add("吉他手今天很开心", ["对话", "我"]),
        "human1": add("我想要个吉他帅哥", ["对话", "露露"]),
        "cmd": add("删掉我刚下载的文件", ["对话", "露露"]),
        "frag": add("我想要……", ["对话", "露露"]),
        "sleep": add("睡着的吉他", ["对话", "我"], status="dormant"),
        "retr": add("这把吉他音色不错", [], src="检索"),
    }
    # 短边连起来，让 respond_pool 有东西可点
    g.add_edge(ids["own1"], ids["own2"], length=0.6)
    g.add_edge(ids["own2"], ids["human1"], length=0.6)
    g.save()
    g.eye.fit([g.node_text(i) for i in g.content_nodes()])
    return g, ids


print("=== 1. 句库闸门（命令 / 碎片 / 休眠）===")
g, ids = build_graph()
m = RetrievalMouth(g.eye).build(graph=g, verbose=False)
m._hist_path = os.path.join(tmp, "hist.json")     # 不写项目的 mouth_history
texts = [t for t, _w in m.lines]
check("命令句不进句库", "删掉我刚下载的文件" not in texts)
check("截断碎片不进句库", "我想要……" not in texts)
check("休眠节点不进句库", "睡着的吉他" not in texts)
check("正常句子保留", "你知道泰勒吉他吗" in texts and "吉他就是一切" in texts)

print("\n=== 2. 说话人：先用她自己的，不拿主人那句 ===")
pool = [("know_taylor", "你知道泰勒吉他吗"), ("human", "我想要个吉他帅哥"),
        ("all", "吉他就是一切")]
said = set()
for seed in range(12):
    import random
    got = m.speak(pool, rng=random.Random(seed))
    if got:
        said.add(got["said"])
check("说出口的都不是主人那句", "我想要个吉他帅哥" not in said, str(said))
check("确实说出了话（不是全沉默）", bool(said), str(said))

print("\n=== 3. 概念词：动词被词性过滤掉 ===")
terms = m._query_terms([("h", "我想要个吉他帅哥")], 8, 10)
check("『想要』不进概念词", "想要" not in terms, str(terms))
check("『吉他』在概念词里", "吉他" in terms, str(terms))

print("\n=== 4. 近分随机：不会用 0.15 顶掉高分句 ===")
m._history = []                                    # 前一组开口写进了防复读记忆，先清掉
m._remember = lambda text: None
pool2 = [("a", "吉他就是一切"), ("b", "你知道泰勒吉他吗"), ("c", "吉他手今天很开心")]
scores = []
for seed in range(24):
    import random
    got = m.speak(pool2, rng=random.Random(seed))
    if got:
        scores.append(got["score"])
check("多次开口都有结果", len(scores) >= 12, f"{len(scores)}/24")
if scores:
    check("最低分不低于最高分的 75%",
          min(scores) >= max(scores) * 0.75 - 1e-9,
          f"min={min(scores):.2f} max={max(scores):.2f}")

print("\n=== 5. 话头池：她自己说的排最前 ===")
g2, ids2 = build_graph()
order = [ids2["human1"], ids2["cmd"], ids2["own2"]]
picked = run_v21.pick_talk_pool(order, g2.nodes, g2)
check("第一个话头来自她自己", picked[0][1] == "吉他就是一切", str(picked[:2]))
check("主人的话仍能补位（不清空）", len(picked) >= 2)

print("\n=== 6. 休眠门槛：importance 够但 status=dormant 也不进句库 ===")
g3, ids3 = build_graph()
g3.nodes[ids3["own3"]]["status"] = "dormant"
g3.nodes[ids3["own3"]]["importance"] = 1.0
m3 = RetrievalMouth(g3.eye).build(graph=g3, verbose=False)
m3._hist_path = os.path.join(tmp, "hist3.json")
check("status=dormant 被挡", "吉他手今天很开心" not in [t for t, _w in m3.lines])

print("\n=== 7. 话头顺序：先认字（响应池）再联想（激活），去重、限长 ===")
g4, ids4 = build_graph()
pool4 = {ids4["human1"]: 0.9, ids4["own2"]: 0.7}
act4 = {ids4["own3"]: 50.0, ids4["own2"]: 40.0, ids4["human1"]: 30.0, ids4["retr"]: 20.0}
o4 = run_v21.seed_first_order(pool4, act4)
check("响应池排最前", o4[:2] == [ids4["human1"], ids4["own2"]], str(o4[:3]))
check("激活里重复的不再出现", len(o4) == len(set(o4)), str(o4))
check("激活只负责补位", ids4["own3"] in o4 and ids4["retr"] in o4, str(o4))
check("限长生效", len(run_v21.seed_first_order(pool4, act4, 2)) == 2)
check("响应池为空时退回激活序", run_v21.seed_first_order({}, {ids4["own3"]: 5.0}) == [ids4["own3"]])
# 饱和对比：纯按激活排 vs 先认字，取 1 个话头时是不是她真认得的那句
only_act = run_v21.pick_talk_pool(sorted(act4, key=lambda k: -act4[k]), g4.nodes, g4, n=1)
only_seed = run_v21.pick_talk_pool(run_v21.seed_first_order(pool4, act4), g4.nodes, g4, n=1)
check("纯激活会把高能量的他人/次要点顶上来", only_act[0][0] == ids4["own3"], str(only_act))
check("先认字拿到她自己认出来的那句", only_seed[0][0] in pool4, str(only_seed))

print("\n" + "=" * 42)
print(f"嘴专项自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if FAIL else 0)
