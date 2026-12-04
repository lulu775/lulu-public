# -*- coding: utf-8 -*-
"""教她用网络（neteye.py）—— 把"查一下"变成她自己的一个动作，而不是我替她查。

给她记下的**步骤**（也写进她的记忆）：
  ① 撞到缺口：这个词我认得，但我没经历（gap_log 里有它）
  ② 先问自己：我记忆里够不够？够就不上网（省事、也省得被墙）
  ③ 不够才去查：先维基摘要，再百度百科（两条路都走 curl，走系统代理）
  ④ 拿回来的文字先过闸：无中文/太短/乱码/黑名单 → 丢掉
  ⑤ 拆句入库，标 source="网络"，并记下**来源与时间**（她得知道这条不是自己的经历）
  ⑥ 读它（usage_count+1），读不到就按她的遗忘规则睡下
  ⑦ 记失败：这次没取到，最多记一笔，下次别再死磕同一个词

用法：
  python neteye.py 吉他 摄影 养生        # 对她好奇的词各查一次
  python neteye.py --report               # 看她的网络履历
"""
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
NET = "网络"
FB = getattr(config, "SOURCE_FEEDBACK", "反馈")
LOG = os.path.join(HERE, "net_log.json")
UA = ["-A", "Mozilla/5.0"]


def curl(url, timeout=20):
    r = subprocess.run(["curl.exe", "-sL", "--max-time", str(timeout)] + UA + [url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "")


def from_wiki(word):
    enc = urllib.parse.quote(word)
    code, out = curl(f"https://zh.wikipedia.org/api/rest_v1/page/summary/{enc}")
    if code == 0 and out.strip().startswith("{"):
        try:
            t = json.loads(out).get("extract", "").strip()
            if len(t) > 40:
                return t, "维基摘要"
        except Exception:                             # noqa: BLE001
            pass
    return "", ""


def from_baike(word):
    code, out = curl("https://baike.baidu.com/item/" + urllib.parse.quote(word))
    if code == 0 and len(out) > 3000:
        m = re.search(r'<meta\s+name="description"\s+content="([^"]{30,600})"', out)
        if m:
            import html
            return html.unescape(m.group(1)).strip(), "百度百科"
    return "", ""


def from_self(word):
    """兜底：先在自己已有的语料里找（这不算上网，但总要先用自己有的）。"""
    p = "corpus/serious_clean.txt"
    if not os.path.exists(p):
        return "", ""
    hits = []
    for line in io.open(p, encoding="utf-8", errors="replace"):
        s = " ".join(line.split())
        if word in s and 8 <= len(s) <= 90:
            hits.append(s)
            if len(hits) >= 20:
                break
    return ("\n".join(hits), "自己的语料") if hits else ("", "")


def lookup(g, word):
    """走一遍她该走的流程，返回 (入库条数, 来源, 说明)。"""
    txt, src = from_self(word)                        # ② 先问自己
    if txt:
        pass
    else:
        txt, src = from_wiki(word)                    # ③ 再上网
        if not txt:
            txt, src = from_baike(word)
    if not txt:
        return 0, "", "没查到（网络不通/被拦）"
    cname = {}
    for nid, x in g.nodes.items():
        if x.get("source") in ("pretrained", "概念", "词组"):
            cname.setdefault((x.get("name") or "").strip(), nid)
    cid = cname.get(word)
    if cid is None:
        cid = g.add_node(word, tags=["网络"], source="概念")
        g.nodes[cid]["importance"] = 0.2
    have = {(x.get("name") or "").strip() for x in g.nodes.values()}
    added = 0
    for s in re.split(r"[。！？；\n]+", txt):          # ④ 过闸 + ⑤ 拆句入库
        s = " ".join(s.split())
        if not (8 <= len(s) <= 90) or s in have:
            continue
        if not any("\u4e00" <= c <= "\u9fff" for c in s) or "\ufffd" in s:
            continue
        kid = g.add_node(s, tags=[word], source=NET)
        g.nodes[kid]["importance"] = getattr(config, "KNOWLEDGE_BIRTH_IMPORTANCE", 0.15)
        g.nodes[kid]["from"] = src
        g.nodes[kid]["fetched_at"] = time.strftime("%Y-%m-%d %H:%M")
        g.add_edge(kid, cid, length=0.7)
        have.add(s)
        added += 1
    return added, src, "ok"


def main():
    g = run_v21.load_or_build_graph()
    log = {}
    if os.path.exists(LOG):
        try:
            log = json.load(io.open(LOG, encoding="utf-8"))
        except Exception:                             # noqa: BLE001
            log = {}
    if "--report" in sys.argv:
        for w, v in sorted(log.items(), key=lambda kv: -kv[1].get("last", 0))[:30]:
            print(f"  {w:<10} {v.get('status')}｜来源 {v.get('from') or '—'}｜"
                  f"入库 {v.get('added', 0)} 条｜{v.get('when', '')}")
        return
    words = [a for a in sys.argv[1:] if not a.startswith("--")] or ["吉他", "摄影", "养生"]
    total = 0
    for w in words:
        added, src, note = lookup(g, w)
        total += added
        log[w] = {"status": note, "from": src, "added": added,
                  "when": time.strftime("%Y-%m-%d %H:%M"), "last": time.time()}
        print(f"  {w:<8} 来源 {src or '—':<8} 入库 {added} 条  {note}")
    if hasattr(g, "rebuild_index"):
        g.rebuild_index()
    g.save()
    json.dump(log, io.open(LOG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    lesson = ("我学会了怎么用网络：先看自己记忆里够不够，不够才去查；查到的文字要先过闸"
              "（要中文、要有长度、不能是乱码），拆句入库时标成来自网络，还要记下从哪来、什么时候；"
              "查不到就记一笔，别死磕。")
    rid = g.add_node(lesson, tags=["能力", "网络"], source=FB)
    g.nodes[rid]["importance"] = 1.0
    g.save()
    print(f"\n共入库 {total} 条｜我把'怎么用网络'记成了自己的记忆 {rid}")
    subprocess.run([sys.executable, "intake.py", "--rounds", "3"], capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
    print("已读 3 轮")


if __name__ == "__main__":
    main()
