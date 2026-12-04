# -*- coding: utf-8 -*-
"""接线的专项回归（_test_wiring.py）—— 防的是"只在生产路径上炸"的那类错。

起因（2026-10-18 23:03）：/api/chat 第一次请求就 500，栈顶是

    for nid in seed_first_order(pool, act)[:24]:
    UnboundLocalError: cannot access local variable 'seed_first_order'

原因：`from run_v21 import pick_talk_pool, seed_first_order` 原本写在函数**中间**，
Python 于是把 `seed_first_order` 当成整个函数的局部变量——上面 evidence 那段先用它，
就炸了。函数里写 import 不会报错、单元测试也测不到，只有真的走一遍才炸。

所以这里做两条静态断言：
  1. server.py / webui.py 函数体内**不允许**出现 import（要么在模块顶部，要么别用）；
  2. server.chat_reply 依赖的那几个名字必须是模块级属性（不是函数内 import 出来的）。

run_v21.py 允许函数内 import：conscience / intake / useit / selfportrait 是可选器官，
缺一个不该让主线起不来——那是设计，不是坑。
"""
import ast
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {extra}")


def inner_imports(path):
    """返回 [(所在函数, 行号, 被导入的模块名)]"""
    tree = ast.parse(open(path, encoding="utf-8-sig").read())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Import):
                    for a in sub.names:
                        out.append((node.name, sub.lineno, a.name.split(".")[0]))
                elif isinstance(sub, ast.ImportFrom):
                    out.append((node.name, sub.lineno, (sub.module or "").split(".")[0]))
    return out


print("=== 1. 服务端/网页端：函数体内不许 import ===")
for f in ("server.py", "webui.py"):
    bad = inner_imports(f)
    check(f"{f} 函数内没有 import", not bad, str(bad[:3]))

print("\n=== 2. /api/chat 依赖的名字必须是模块级 ===")
import server                                       # noqa: E402
for name in ("seed_first_order", "pick_talk_pool", "reception",
             "graph_to_mood_view", "load_or_build_graph"):
    check(f"server.{name} 在模块级", hasattr(server, name))

print("\n=== 3. chat_reply 的局部变量里没有同名 import 污染 ===")
src = server.chat_reply.__code__.co_varnames
check("chat_reply 没把 seed_first_order 当局部变量", "seed_first_order" not in src, str(src))

print("\n=== 4. 主线允许的可选器官仍是懒加载（设计如此）===")
main_bad = inner_imports("run_v21.py")
lazy = {mod for _f, _ln, mod in main_bad}
check("run_v21 可选器官是懒加载", {"conscience", "intake", "useit"} <= lazy, str(sorted(lazy)))

print("\n" + "=" * 42)
print(f"接线专项自检: {PASS} PASS / {FAIL} FAIL")
print("=" * 42)
sys.exit(1 if FAIL else 0)
