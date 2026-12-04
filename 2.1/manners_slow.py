# -*- coding: utf-8 -*-
"""慢慢教（manners_slow.py）——每次只提醒一遍，像人一样，反复几次才真改。

为什么不一口气压到底：她的 importance 是"在意程度"，一次从 1.0 砸到 0.05 不是教养，
是把她的话打没了。真实的改变是每次 ×0.6，5 次左右才从 1.0 落到 0.12 以下——
**这正好是一句习惯用语被人提醒五六次才改掉的样子。**

用法：python manners_slow.py [遍数，默认1]     # 每天/每次会话跑一遍即可
进度存在 manners_progress.json，可随时看趋势。
"""
import io
import json
import os
import re
import shutil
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
PROG = os.path.join(HERE, "manners_progress.json")
THRESH = getattr(config, "TALK_MOUTH_MIN_IMPORTANCE", 0.12)
CATS = {
    "私密": ("加速", "顶", "插入", "插进", "揉", "扣", "舔", "咬你", "含住", "夹", "射",
             "脱掉", "脱光", "上床", "睡你", "高潮", "发情", "抽插", "射进", "湿了", "硬了",
             "骑", "推倒", "压住", "解开", "伸进", "深处", "肉棒", "小穴", "龟头", "阴唇",
             "乳头", "做爱", "性交", "口交", "自慰", "淫", "骚", "跳蛋", "呻吟", "浪叫",
             "母狗", "干你", "干我", "操", "睡我", "上你", "脱衣", "光着"),
    "系统": ("已完成", "已成功", "已复制", "备份", "路径", ".json", ".py", "C:\\", "D:\\",
             "E:\\", "报错", "Traceback", "日志", "命令行", "源文件", "配置文件", "字节"),
    "失礼": ("快点", "闭嘴", "滚", "少废话", "别废话", "烦死了", "你懂什么", "不许",
             "必须听", "听我的"),
}


def which(t):
    for name, pats in CATS.items():
        if any(p in t for p in pats):
            return name
    s = re.sub(r"[\s，。！？…、~～,.!?\u3000]", "", t or "")
    if len(s) <= 2:
        return "空话"
    return ""


PASSES = int(sys.argv[1]) if len(sys.argv) > 1 else 1
g = run_v21.load_or_build_graph()
targets = [(nid, x.get("name") or "") for nid, x in g.nodes.items()
           if x.get("source") in ("对话", "检索", "自动生长") and which(x.get("name") or "")]
prog = {}
if os.path.exists(PROG):
    try:
        prog = json.load(io.open(PROG, encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        prog = {}
n_pass = int(prog.get("passes", 0))
print(f"这一轮教第 {n_pass+1}~{n_pass+PASSES} 遍｜目标 {len(targets)} 句（一条不删）")

for i in range(PASSES):
    n_pass += 1
    for nid, t in targets:
        if nid not in g.nodes:
            continue
        ev = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "impulse": 0.5, "arousal": 0.4,
              "fluency": 1.0, "curiosity": 0, "said": t, "used_ids": [nid],
              "evidence": f"第{n_pass}次提醒", "reaction": ""}
        talk.learn(ev, g, "冷场")
    m = M.RetrievalMouth(g.eye).build(graph=g, verbose=False)
    left = sum(1 for t, _w in m.lines if which(t))
    imp = [float(g.nodes[n].get("importance", 0)) for n, _t in targets if n in g.nodes]
    avg = sum(imp) / max(1, len(imp))
    print(f"  第{n_pass}遍：句库 {len(m.lines)} 句｜没教养的 {left} 句｜这些句子均在意 {avg:.3f}"
          f"（门槛 {THRESH}）")
    prog.setdefault("history", []).append({"pass": n_pass, "left": left, "avg_imp": round(avg, 4),
                                           "when": time.strftime("%Y-%m-%d %H:%M")})
prog["passes"] = n_pass
json.dump(prog, io.open(PROG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"\n已存盘；进度在 {os.path.basename(PROG)}。"
      f"下一轮再跑一次即可（约再压 ×0.6）——她需要被提醒几次，这很正常。")
