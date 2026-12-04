# -*- coding: utf-8 -*-
"""她此刻的自画像（selfportrait.py，2026-10-18）。

一张卡，原地更新：节点/边/大小、知识多少条醒着多少、句库多大、来源分布、装配耗时。
为什么原地更新：每轮都新增一张会把她自己的图堆满；画像只该有最新的一张。
谁调用：run_v21.run_round 轮末（落盘前）、teach_self_code.py、需要时手动 refresh。
"""
import os
import time
from collections import Counter

import config

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
TAG = "自画像"


def build_text(g, mouth_lines=None):
    sources = Counter(n.get("source") or "?" for n in g.nodes.values())
    top = "、".join(f"{k}{v}" for k, v in sources.most_common(5))
    kids = [n for n in g.nodes.values() if n.get("source") == WORLD]
    awake = sum(1 for n in kids if n.get("status") != "dormant")
    path = getattr(g, "path", config.GRAPH_FILE)
    size = os.path.getsize(path) / 1048576 if os.path.exists(path) else 0
    load = getattr(g, "load_seconds", None)
    load_s = f"装配 {load}s；" if load is not None else ""
    lines = "—" if mouth_lines is None else mouth_lines
    return (f"我的自画像（{time.strftime('%Y-%m-%d %H:%M')}）：{len(g.nodes)} 个节点、"
            f"{len(g.edges)} 条边、{size:.1f} MB；{load_s}知识 {len(kids)} 条、醒着 {awake}；"
            f"句库 {lines} 句；来源分布 {top}。")


def refresh(g, hub_id=None, mouth_lines=None):
    """更新（或新建）那张自画像，返回 (id, 文本)。"""
    if mouth_lines is None:
        try:
            import talk
            mouth_lines = len(talk._MOUTH.lines) if talk._MOUTH else 0
        except Exception:                             # noqa: BLE001
            mouth_lines = None
    text = build_text(g, mouth_lines)
    old = next((n for n in g.nodes.values() if TAG in (n.get("tags") or [])), None)
    if old:
        old["name"] = text
        old["last_active"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return old["id"], text
    nid = g.add_node(text, tags=["教学", "自述", TAG], source=WORLD, importance=0.3)
    if hub_id:
        g.add_edge(nid, hub_id, length=0.7)
    return nid, text
