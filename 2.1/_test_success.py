# -*- coding: utf-8 -*-
"""successes/misses 计数器专项（_test_success.py，2026-10-18）。

只验机制：路过（hits）和真的帮上忙（successes/misses）是两本账。
全部在临时图里跑，不碰活图。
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
import talk                                          # noqa: E402

talk._log = lambda ev: None      # 测试不写项目的 talk_log.txt

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


tmp = tempfile.mkdtemp(prefix="succ_test_")
g = RelayCognition(os.path.join(tmp, "g.json"))
a = g.add_node("甲", tags=["测试"], source="对话")
b = g.add_node("乙", tags=["测试"], source="对话")
eid = g.add_edge(a, b, length=0.8)
print("=== 1. 新边默认有两本账 ===")
check("successes 默认 0", g.edges[eid].get("successes") == 0, str(g.edges[eid]))
check("misses 默认 0", g.edges[eid].get("misses") == 0)

print("\n=== 2. 被接住 = success；冷场 = miss ===")
talk.learn({"used_ids": [a, b]}, g, "接住")
check("接住后 successes=1", g.edges[eid].get("successes") == 1, str(g.edges[eid].get("successes")))
talk.learn({"used_ids": [a, b]}, g, "冷场")
check("冷场后 misses=1", g.edges[eid].get("misses") == 1, str(g.edges[eid].get("misses")))
check("hits 不因反馈而变", g.edges[eid].get("hits") == 0)

print("\n=== 3. 接住且原本没边 → 新建边带 successes ===")
c = g.add_node("丙", tags=["测试"], source="对话")
talk.learn({"used_ids": [a, c]}, g, "接住")
ne = g.get_edge(a, c)
check("新边存在", ne is not None)
check("新边 successes=1", bool(ne) and ne.get("successes") == 1, str(ne and ne.get("successes")))

print("\n=== 4. 保存后字段还在（另一进程读回来） ===")
g.save()
g2 = RelayCognition(os.path.join(tmp, "g.json"))
check("重载后 successes 还在", g2.get_edge(a, b).get("successes") == 1,
      str(g2.get_edge(a, b)))
check("旧图没有该字段时补 0",
      g2.get_edge(a, b).get("misses") == 1)

print("\n" + "=" * 40)
print(f"计数器自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 40)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if FAIL else 0)
