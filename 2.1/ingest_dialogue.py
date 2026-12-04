# -*- coding: utf-8 -*-
"""
ingest_dialogue.py —— 把咱俩的对话语料倒进记忆图
====================================================================
主理人要求（2026-08-24）："拆了！赶紧把对话语料丢进去"

思路：
  对话里的原话就是最好的"人话"——把露露/我说过的完整句子直接存成节点，
  以后话系统抓词块时能抓到整句，说出来的就是人话（不是词块拼贴）。

  * 节点：语料里每句有信息量的中文话 -> add_node(source="对话")
  * 边：相邻出现的话之间建共现边（length 0.8，对话上下文连着）
  * 已有节点不重复建，只增 usage

用法：python ingest_dialogue.py [语料文件]
"""
import os
import re
import sys
import uuid

import config
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

from relay_cognition import RelayCognition

DEFAULT_CORPUS = "dialogue_corpus.txt"
GRAPH = config.GRAPH_FILE

# 过滤：只要纯中文为主的短句（4~40字），丢掉系统话、太碎的话
def is_keep(line):
    body = line
    if "]" in body and ":" in body:
        body = body.split(":", 1)[1] if ":" in body else body
    body = body.strip()
    if len(body) < 4 or len(body) > 40:
        return False
    zh = len(re.findall(r"[\u4e00-\u9fff]", body))
    if zh < 3:
        return False
    # 丢掉明显的机器话/命令
    if re.search(r"(查看所有任务|删除任务|以后不要|记住了|知道啦|好的|嗯嗯|OK|可以)", body):
        return False
    return True


def parse_lines(corpus_path):
    """解析成 [(who, text)]"""
    items = []
    with open(corpus_path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            m = re.match(r"^(?:\[[^\]]*\]\s*)?(\S+?):\s*(.*)$", ln)
            if not m:
                continue
            _, who, text = (None, *m.groups())
            text = text.strip()
            if is_keep(text):
                items.append((who, text))
    return items


def main():
    corpus = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CORPUS
    items = parse_lines(corpus)
    print(f"语料 {corpus}: 共解析出 {len(items)} 句可入图的话")

    g = RelayCognition(GRAPH)
    before_n, before_e = len(g.nodes), len(g.edges)

    # 已有节点名字 -> id，避免重复建
    name2id = {n.get("name") or n.get("title"): n["id"] for n in g.nodes.values()}

    ids = []
    added = reused = 0
    for who, text in items:
        if text in name2id:
            nid = name2id[text]
            # 已有：轻量加一次使用痕迹（有 usage_count 就 +1）
            if "usage_count" in g.nodes[nid]:
                g.nodes[nid]["usage_count"] += 1
            reused += 1
        else:
            nid = g.add_node(text, tags=["对话", who], source="对话")
            name2id[text] = nid
            added += 1
        ids.append(nid)

    # 相邻共现边（同一对话流里的前后句互相认识）
    edges = 0
    for i in range(len(ids) - 1):
        a, b = ids[i], ids[i + 1]
        if g.get_edge(a, b):
            continue
        g.add_edge(a, b, length=0.8)
        edges += 1

    g.save()
    after_n, after_e = len(g.nodes), len(g.edges)
    print(f"\n入图完成：新增 {added} 节点 / 复用 {reused} / 新建 {edges} 条对话边")
    print(f"记忆图：{before_n}->{after_n} 节点，{before_e}->{after_e} 边")
    print(f"已落盘: {GRAPH}")

    # 展示几条新长出来的节点
    new_names = [n.get("name") for n in g.nodes.values()
                 if n.get("source") == "对话" and n.get("name") not in [
                     "经常在直播间发弹幕", "关注了好多主播", "喜欢画图展示想法",
                     "想学点绘画技巧", "你还记得我喜欢看直播吗", "我最近迷上烘焙了"]]
    print("\n新入图的话（节选 10 条）：")
    for nm in new_names[:10]:
        print("  ·", nm)


if __name__ == "__main__":
    main()
