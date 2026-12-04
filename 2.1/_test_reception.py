# -*- coding: utf-8 -*-
"""接住的专项回归（_test_reception.py）—— 只看机制，不看话好不好听。

覆盖：
  1. 接上了 → 只缩原本就有的边，缩多少按 hit 算
  2. 没接上 → 一条边都不动（不贴"冷场"标签、不罚）
  3. 已经是下限 0.15 → 不动
  4. apply 只写 length / rc，不碰 hits / usage_count / importance
  5. said_nodes 过滤自指 / 中继 / 不存在的 id
  6. 不凭空建边（两个 core 之间本来没边就跳过）
  7. read_activation 是只读的（点火不写 hits）
  8. 没得学的时候（used_ids 空）如实返回 ok=False

全部在临时目录里跑：不碰活图、不落盘。
"""
import os
import shutil
import sys
import tempfile
import time
import uuid

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import config                                        # noqa: E402
import reception                                     # noqa: E402
from relay_cognition import RelayCognition           # noqa: E402
from semantic_eye import SemanticEye                 # noqa: E402

PASS = FAIL = 0
tmp = tempfile.mkdtemp(prefix="rc_test_")


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


def build(edge_ab=0.8):
    g = RelayCognition(os.path.join(tmp, f"g_{uuid.uuid4().hex[:8]}.json"),
                       eye=SemanticEye(mode="idf"))

    def add(name, src="对话"):
        nid = g.add_node(name, tags=["对话"], source=src)
        g.nodes[nid]["importance"] = 0.3
        return nid

    a = add("深海回响上线了")
    b = add("深海场景很安静")
    c = add("完全无关的别的话")
    g.add_edge(a, b, length=edge_ab)
    g.add_edge(b, c, length=1.2)
    g.eye.fit([g.node_text(i) for i in g.content_nodes()])
    return g, {"a": a, "b": b, "c": c}


print("=== 1. 接上了：只缩原本就有的边，缩多少按 hit 算 ===")
g, ids = build()
rep = reception.measure(g, [ids["a"]], {ids["a"]: 5.0, ids["b"]: 4.0, ids["c"]: 0.1})
check("core 是她说的地方", rep["core"] == [ids["a"]], str(rep["core"]))
check("echo 落在 1 跳邻居里", rep["echo"] == [ids["b"]], str(rep["echo"]))
check("只动一条边", len(rep["pairs"]) == 1, str(rep["pairs"]))
if rep["pairs"]:
    a, b, old, new, w = rep["pairs"][0]
    expect = max(float(config.RECEPTION_FLOOR),
                 round(old * (1 - float(config.RECEPTION_RATIO) * rep["hit"] * w), 3))
    check("新长度按 hit×比例算", abs(new - expect) < 1e-9, f"{new} vs {expect}")
    check("确实变短了", new < old, f"{old}->{new}")
    check("权重复合（接话桥 0.6）", abs(w - reception.ECHO_W) < 1e-9, str(w))

print("\n=== 2. 没接上：一条边都不动，也不罚 ===")
g2, ids2 = build()
before = g2.get_edge(ids2["a"], ids2["b"])["length"]
rep2 = reception.measure(g2, [ids2["a"]], {ids2["a"]: 0.1, ids2["b"]: 9.0, ids2["c"]: 8.0})
check("core 空", rep2["core"] == [], str(rep2["core"]))
check("没有要缩的边", rep2["pairs"] == [], str(rep2["pairs"]))
check("hit 很低", rep2["hit"] < 0.5, str(rep2["hit"]))
reception.apply(g2, rep2)
check("边长一点没变（不贴冷场标签）",
      g2.get_edge(ids2["a"], ids2["b"])["length"] == before)

print("\n=== 3. 已经是下限：不动 ===")
g3, ids3 = build(edge_ab=float(config.RECEPTION_FLOOR))
rep3 = reception.measure(g3, [ids3["a"]], {ids3["a"]: 5.0, ids3["b"]: 4.0})
check("下限不再往下缩", rep3["pairs"] == [], str(rep3["pairs"]))

print("\n=== 4. apply 只写 length / rc ===")
g4, ids4 = build()
e4 = g4.get_edge(ids4["a"], ids4["b"])
hits0, rc0 = int(e4["hits"]), int(e4.get("rc", 0))
u0 = g4.nodes[ids4["a"]]["usage_count"]
imp0 = g4.nodes[ids4["a"]]["importance"]
rep4 = reception.measure(g4, [ids4["a"]], {ids4["a"]: 5.0, ids4["b"]: 4.0})
changed = reception.apply(g4, rep4)
e4 = g4.get_edge(ids4["a"], ids4["b"])
check("有改动记录", len(changed) == 1, str(changed))
check("rc 记了这次接住", int(e4.get("rc", 0)) == rc0 + 1, f"{rc0}->{e4.get('rc')}")
check("hits 没被碰", int(e4["hits"]) == hits0)
check("usage_count 没被碰", g4.nodes[ids4["a"]]["usage_count"] == u0)
check("importance 没被碰", g4.nodes[ids4["a"]]["importance"] == imp0)

print("\n=== 5. said_nodes 过滤自指 / 中继 / 野 id ===")
g5, ids5 = build()
relay = g5.add_relay(ids5["a"], ids5["c"], value=0.5)
kept = reception.said_nodes(g5, ["__self__", relay, "N-NOPE", ids5["a"], ids5["a"]])
check("留下真节点且去重", kept == [ids5["a"]], str(kept))

print("\n=== 6. 不凭空建边（两个 core 之间原本没边就跳过）===")
g6, ids6 = build()
a1, a2 = ids6["a"], ids6["c"]              # a 和 c 之间没有边
filler = {f"X{i}": 0.1 for i in range(8)}  # 垫底能量，让两个点都进前半段（中位数以上）
rep6 = reception.measure(g6, [a1, a2], {a1: 5.0, a2: 4.0, ids6["b"]: 0.5, **filler})
check("两个点都算 core", set(rep6["core"]) == {a1, a2}, str(rep6["core"]))
check("hit 用两个点的均值", 0.0 < rep6["hit"] <= 1.0, str(rep6["hit"]))
check("不认识的点不接（a1-a2 跳过）", rep6["skip"] >= 1, str(rep6["skip"]))
reception.apply(g6, rep6)
check("真的没新建 a1-a2", g6.get_edge(a1, a2) is None)

print("\n=== 7. read_activation 是只读的 ===")
g7 = RelayCognition(os.path.join(tmp, f"g_{uuid.uuid4().hex[:8]}.json"))
n1 = g7.add_node("深海回响上线了", tags=["深海"], source="对话")
n2 = g7.add_node("深海场景很安静", tags=["深海"], source="对话")
g7.add_edge(n1, n2, length=0.6)
hits_before = sum(int(e["hits"]) for e in g7.edges.values())
nodes_before, edges_before = len(g7.nodes), len(g7.edges)
energy = reception.read_activation(g7, "深海")
check("点着了东西", bool(energy), str(len(energy)))
check("hits 没涨（不是 feed 那种会记的扩散）",
      sum(int(e["hits"]) for e in g7.edges.values()) == hits_before)
check("没长新节点/新边", (len(g7.nodes), len(g7.edges)) == (nodes_before, edges_before))

print("\n=== 9. 复用 g.last_energy（server / webui 走这条：不重算一遍）===")
g9 = RelayCognition(os.path.join(tmp, f"g_{uuid.uuid4().hex[:8]}.json"))   # char 眼，不用拟合
n1 = g9.add_node("深海回响上线了", tags=["深海"], source="对话")
n2 = g9.add_node("深海场景很安静", tags=["深海"], source="对话")
g9.add_edge(n1, n2, length=0.8)
g9.feed("深海回响上线了", learn=False, grow=False)      # 不落盘、不长节点
check("feed 留下了 last_energy", bool(g9.last_energy), str(len(g9.last_energy)))
rep9 = reception.reinforce(g9, {"used_ids": [n1]}, "深海回响上线了",
                           write=False, energy=g9.last_energy)
check("拿这份能量能算接住", rep9["ok"] is True, str(rep9.get("reason")))
check("hit 在 0~1", 0.0 <= rep9["hit"] <= 1.0, str(rep9["hit"]))
check("跟自己点火算的一样",
      abs(rep9["hit"] - reception.measure(g9, [n1], reception.read_activation(g9, "深海回响上线了"))["hit"]) < 1e-9)

print("\n=== 10. 时间闸：隔太久不算同一段对话 ===")
rep10 = reception.reinforce(g9, {"used_ids": [n1], "_at": time.time() - 10 ** 6},
                            "深海回响上线了", energy=g9.last_energy)
check("隔 11 天不判接住", rep10["ok"] is False and "不算同一段对话" in rep10["reason"], str(rep10.get("reason")))

print("\n=== 8. 没得学的时候如实返回 ===")
g8, ids8 = build()
rep8 = reception.reinforce(g8, {"used_ids": []}, "深海", write=False)
check("ok=False", rep8["ok"] is False, str(rep8))
check("说清原因", "没落在任何记忆节点上" in rep8.get("reason", ""), rep8.get("reason", ""))
check("describe 不掉链子", isinstance(reception.describe(g8, rep8), str))

print("\n=== 11. 局部闸：热节点不能把无关的一句判成接住 ===")
g11, ids11 = build()
energy11 = {ids11["a"]: 5.0, ids11["b"]: 4.0, ids11["c"]: 0.1, "HOT": 9.0}
# 主人这句话只认出了 c（离她说的 a 很远）→ 不该算接住
rep11 = reception.measure(g11, [ids11["a"]], energy11, pool={ids11["c"]})
check("说的地方不在池子附近 → core 空", rep11["core"] == [], str(rep11["core"]))
check("说清是热节点假阳性", "假阳性" in rep11.get("reason", ""), rep11.get("reason", ""))
check("一条边都不缩", rep11["pairs"] == [], str(rep11["pairs"]))
# 主人这句话认出了 a（或 a 的一跳邻居）→ 才算接住
rep11b = reception.measure(g11, [ids11["a"]], energy11, pool={ids11["a"]})
check("池子碰到她说的地方 → core 里有她", rep11b["core"] == [ids11["a"]], str(rep11b["core"]))
check("落点也在池子附近", ids11["b"] in rep11b["echo"], str(rep11b["echo"]))
rep11c = reception.measure(g11, [ids11["a"]], energy11, pool={ids11["b"]})   # 1 跳邻居也算碰到
check("池子碰到一跳邻居也算", rep11c["core"] == [ids11["a"]], str(rep11c["core"]))
rep11d = reception.measure(g11, [ids11["a"]], energy11, pool=set())
check("池子空 → 直接不算", rep11d["core"] == [] and "一个词都没认出来" in rep11d["reason"])

print("\n" + "=" * 42)
print(f"接住专项自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if FAIL else 0)
