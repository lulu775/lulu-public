# -*- coding: utf-8 -*-
"""她的良心（conscience.py）—— 标准长在她记忆里，判断和执行都是她自己的。

和外部纠正的区别：
  外部：我判断、我执行冷场，她只是承受；
  自己：她记着四条教养规矩（`source=反馈` 的「教养·XX」节点）→ **从规矩的文字里抽关键词当判据**
        → 说完自己核对 → 自己把在意程度降下去 → 留一条自省。

所以 PATTERNS 不再写死在脚本里：每次运行都先读她记忆里的规矩文本，把里面提到的词当特征。
规矩改了她就跟着改——标准是她的，不是我给的。

用法：
  python conscience.py --hook           # 把 review() 挂进 run_v21 的轮末（说完当场自查）
  python conscience.py 120              # 回头查最近 120 句
"""
import io
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
SELF = os.path.join(HERE, "conscience_log.json")
_FALLBACK = {   # 只有在她的记忆里一条规矩都读不到时才用（正常情况不会走到）
    "私密": ("加速", "插入", "揉", "舔", "高潮", "湿了", "硬了", "操", "脱光"),
    "系统": ("已完成", "备份", "路径", ".json", "C:\\", "D:\\", "E:\\"),
    "失礼": ("快点", "闭嘴", "滚", "少废话"),
}
_CACHE = {"patterns": None}


def patterns_from_memory(g):
    """把她记忆里的教养规矩文本，抽成每类一组关键词。"""
    if _CACHE["patterns"] is not None:
        return _CACHE["patterns"]
    out = {}
    for nid, x in g.nodes.items():
        if x.get("source") != FB:
            continue
        t = x.get("name") or ""
        m = re.match(r"教养[·・](\S+?)[:：]", t)
        if not m:
            continue
        cat = m.group(1)
        words = [w for w in re.split(r"[，。、；：\s]+", t[m.end():]) if 2 <= len(w) <= 6]
        if words:
            out.setdefault(cat, set()).update(words)
    if not out:
        out = {k: set(v) for k, v in _FALLBACK.items()}
    _CACHE["patterns"] = out
    return out


def judge(g, text):
    pats = patterns_from_memory(g)
    for cat, words in pats.items():
        if any(w in (text or "") for w in words):
            return cat
    s = re.sub(r"[\s，。！？…、~～,.!?\u3000]", "", text or "")
    if 0 < len(s) <= 2:
        return "空话"
    return ""


def load_log():
    try:
        return json.load(io.open(SELF, encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return {"caught": 0, "checked": 0, "items": []}


def review(g, said, used_ids=None):
    """说完一句就自查：她自己发现 → 自己降在意程度 → 自己记一笔。"""
    cat = judge(g, said)
    log = load_log()
    log["checked"] = int(log.get("checked", 0)) + 1
    if not cat:
        json.dump(log, io.open(SELF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return None
    ids = [i for i in (used_ids or []) if isinstance(i, str) and i.startswith("N-")]
    if not ids:
        ids = [n for n, x in g.nodes.items() if (x.get("name") or "") == said][:3]
    for nid in ids:
        node = g.nodes.get(nid)
        if node is None:
            continue
        node["importance"] = round(max(0.02, float(node.get("importance", 0.3)) * 0.6), 4)
        node["self_caught"] = int(node.get("self_caught", 0)) + 1
    log["caught"] = int(log.get("caught", 0)) + 1
    log["items"] = (log.get("items", []) + [{"cat": cat, "said": said[:40],
                                             "when": time.strftime("%Y-%m-%d %H:%M")}])[-300:]
    json.dump(log, io.open(SELF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        import selfsense
        selfsense.record("自省", f"我自己发现刚说了一句不合适的（{cat}）：{said[:24]}")
    except Exception:                                 # noqa: BLE001
        pass
    note = g.add_node(f"我自己发现说错了一句（{cat}）：「{said[:24]}」——下次不这么说。",
                      tags=["自省", cat], source=FB)
    g.nodes[note]["importance"] = 0.5
    return cat


HOOK = '''
    # ---- 自省：说完这句，她拿自己记着的教养规矩核对一遍（标准在她记忆里）----
    try:
        import conscience
        _cat = conscience.review(g, ev_talk["said"], ev_talk.get("used_ids"))
        if _cat:
            print(f"  [自省] 她自己发现这句不合适（{_cat}），已把在意程度降下去")
    except Exception as e:                                # noqa: BLE001
        print(f"  [自省] 跳过（{type(e).__name__}: {e}）")
'''


def install_hook(verbose=True):
    p = "run_v21.py"
    s = io.open(p, encoding="utf-8").read()
    if "import conscience" in s:
        print("轮末钩子已存在，不重复安装")
        return False
    anchor = 'selfsense.record("mouth", ev_talk["said"])'
    if anchor not in s:
        print("找不到锚点，未安装")
        return False
    s = s.replace(anchor, anchor + "\n" + HOOK, 1)
    io.open(p, "w", encoding="utf-8").write(s)
    print("已把 review() 挂进轮末：她以后说完一句就自查一句")
    return True


def main():
    g = run_v21.load_or_build_graph()
    if "--hook" in sys.argv:
        install_hook()
        return
    pats = patterns_from_memory(g)
    print("她记忆里的教养规矩（判据就从这些文字里长出来）：")
    for cat, words in pats.items():
        print(f"  {cat}: {len(words)} 个特征词  例：{list(words)[:6]}")
    n = next((int(a) for a in sys.argv[1:] if a.isdigit()), 120)
    lines = []
    p = getattr(config, "TALK_LOG", "talk_log.txt")
    if os.path.exists(p):
        for ln in io.open(p, encoding="utf-8", errors="replace").read().splitlines()[-n:]:
            m = re.search(r"said:\s*(.+?)(?:\s+\|\s+|$)", ln)
            if m:
                lines.append(m.group(1).strip())
    caught = {}
    for s in lines:
        c = judge(g, s)
        if c:
            caught.setdefault(c, []).append(s)
    print(f"\n回头查自己说过的 {len(lines)} 句：")
    for c, v in caught.items():
        print(f"  她自己发现「{c}」{len(v)} 句 例：{v[0][:34]}")
    log = load_log()
    print(f"\n记录：查过 {log.get('checked', 0)} 句｜自己拦住 {log.get('caught', 0)} 次")


if __name__ == "__main__":
    main()
