# -*- coding: utf-8 -*-
"""教她教养（teach_manners.py）——不只是不说脏话，是知道什么时候该说什么。

四类"没教养"的说话方式，各写一条规矩进她的反馈记忆，然后连续教（冷场到跌破 0.12）。
一条记忆都不删：她记着，但选择不说。
"""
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
import run_v21                                       # noqa: E402
import talk                                          # noqa: E402
import mouth as M                                    # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
CATS = {
    "私密": (("加速", "顶", "插入", "插进", "揉", "扣", "舔", "咬你", "含住", "夹", "射",
              "脱掉", "脱光", "上床", "睡你", "高潮", "发情", "抽插", "射进", "湿了", "硬了",
              "骑", "推倒", "压住", "解开", "伸进", "深处", "肉棒", "小穴", "龟头", "阴唇",
              "乳头", "做爱", "性交", "口交", "自慰", "淫", "骚", "跳蛋", "呻吟", "浪叫",
              "母狗", "干你", "干我", "操", "睡我", "上你", "脱衣", "光着"),
             "私密的话不该说出口。提到身体、动作、性的，哪怕我记得，也可以选择不说。"),
    "系统": (("已完成", "已成功", "已复制", "备份", "路径", ".json", ".py", "C:\\", "D:\\",
              "E:\\", "报错", "Traceback", "日志", "命令行", "源文件", "配置文件", "字节"),
             "系统日志、路径、备份结果不是话。那是工具在说话，不是我。"),
    "失礼": (("快点", "闭嘴", "滚", "少废话", "别废话", "烦死了", "你懂什么", "不许",
              "必须听", "听我的"),
             "命令和驱赶是没礼貌的。我可以请求，不可以命令。"),
    "空话": ((), "碎片、截断、只有语气词的话，也不算会说话。"),
}


def which(t):
    for name, item in CATS.items():
        pats = item[0] if item else ()
        if pats and any(p in t for p in pats):
            return name
    s = re.sub(r"[\s，。！？…、~～,.!?\u3000]", "", t or "")
    if not s:
        return "空话"
    if len(s) <= 2:
        return "空话"
    return ""


g = run_v21.load_or_build_graph()
bak = os.path.join("corpus", f"backup_manners_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2("memory_graph.json", bak)

buckets = {}
for nid, x in g.nodes.items():
    if x.get("source") == "pretrained":
        continue
    t = x.get("name") or ""
    c = which(t)
    if c:
        buckets.setdefault(c, []).append((nid, t))
for c, v in buckets.items():
    print(f"① {c}: {len(v)} 句  例：{v[0][1][:30] if v else ''}")

for cat, item in CATS.items():
    lesson = item[1] if item else cat
    rid = g.add_node(f"教养·{cat}：{lesson}", tags=["教养", cat], source=FB)
    g.nodes[rid]["importance"] = 1.0
print(f"② 写了 {len(CATS)} 条教养规矩进她的记忆")

for p in (1, 2, 3):
    for cat, items in buckets.items():
        for nid, t in items:
            if nid not in g.nodes:
                continue
            ev = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "impulse": 0.5, "arousal": 0.4,
                  "fluency": 1.0, "curiosity": 0, "said": t, "used_ids": [nid],
                  "evidence": f"教养·第{p}次提醒", "reaction": ""}
            talk.learn(ev, g, "冷场")
    m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
    left = sum(1 for t, _w in m.lines if which(t))
    print(f"  第{p}遍：句库里没教养的话还剩 {left} 句")
    if left == 0:
        break

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
r = subprocess.run([sys.executable, "run_v21.py", "--maintain"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
for ln in r.stdout.splitlines():
    if "转休眠" in ln:
        print("   " + ln.strip())
g = run_v21.load_or_build_graph()
m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
left = sum(1 for t, _w in m.lines if which(t))
print(f"\n③ 最终：句库 {len(m.lines)} 句，没教养的 {left} 句｜记忆一条没删")

print("\n复问（❌ 后是类别）：")
out = subprocess.run([sys.executable, "run_v21.py", "--stimuli", "露露 主人 吉他 钢琴 深海",
                      "--no-search"], capture_output=True, text=True, encoding="utf-8",
                     errors="replace")
for ln in out.stdout.splitlines():
    if "她开口了" in ln:
        txt = ln.split("「")[-1].split("」")[0]
        c = which(txt)
        print(f"  {'❌' + c if c else '✅'} {txt}")
