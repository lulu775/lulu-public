# -*- coding: utf-8 -*-
"""
v2.0 预训练骨架生成器
=====================
让图"出生即懂"：从概念词表出发，用向量语义距离建一张稀疏的
世界常识骨架图，之后对话经验再往骨架上长。

对应 设计思路.md §4（向量预训练图）：
  - 只带骨架，不全塞：高频、高信息量、含义稳定的概念
  - 稀疏才有思考：每节点只连 top_k 个最近邻，避免全连接爆炸
  - 预训练边也要过事实验证：边上 hits 初始为 0，不被思考路径
    走到就会衰退（接 v1.x 既有生命周期机制）

用法：
  python build_pretrained_graph.py                 # 用内置演示词表 + char 眼睛(兜底)
  python build_pretrained_graph.py --eye vector    # 向量模式（需传 encoder）
  python build_pretrained_graph.py --concepts 词表.txt --out skeleton.json
"""

import argparse
import json
import os
import sys
import uuid

import numpy as np

from semantic_eye import SemanticEye

# 内置演示词表：一组"应该互相认识"的概念（语义近邻簇）
DEMO_CONCEPTS = [
    "直播", "开播", "主播", "直播带货", "弹幕", "观众",
    "唱歌", "音乐", "歌曲", "乐器", "吉他",
    "画画", "绘画", "画图", "插画", "颜料", "画布",
    "猫", "猫咪", "猫粮", "宠物", "狗",
    "框架", "聚类", "算法", "模型", "向量", "神经网络", "训练",
    "粉丝", "关注",
]

# 概念描述：给每个概念补一句"它是谁"，帮助向量模型理解中文短词
CONCEPT_DESC = {
    "直播": "网络直播", "开播": "开始直播", "主播": "网络直播的主播",
    "直播带货": "通过直播卖货", "弹幕": "直播或视频的实时评论", "观众": "观看直播的人",
    "唱歌": "唱歌曲", "音乐": "音乐艺术", "歌曲": "一首歌", "乐器": "演奏音乐的器具",
    "吉他": "一种弦乐器",
    "画画": "绘画创作", "绘画": "画画艺术", "画图": "画画",
    "插画": "插图绘画", "颜料": "画画用的颜料", "画布": "画画用的布",
    "猫": "猫咪动物", "猫咪": "猫", "猫粮": "喂猫的食物", "宠物": "养在家里的动物",
    "狗": "狗狗动物",
    "框架": "编程框架或结构框架", "聚类": "把相似的东西聚在一起",
    "算法": "计算方法", "模型": "机器学习模型", "向量": "数学向量或词向量",
    "神经网络": "人工神经网络", "训练": "机器学习训练",
    "粉丝": "喜欢主播的人", "关注": "关注主播",
}


def gen_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def build_skeleton(concepts, eye, top_k=3, sim_min=0.30, out="pretrained_skeleton.json",
                   verbose=True):
    """
    概念列表 → 稀疏骨架图。
    - 每个概念一个节点
    - 每节点只保留 top_k 个相似度最高的邻居（对称边去重）
    - 相似度低于 sim_min 的不连
    边长度 = (1 - 相似度) × 3，相似度越高边越短（越强的关联越近）
    verbose=False 时不打印任何东西（万级概念批量跑用）。
    """
    # 0. 去重保序（调用方可能直接传含重复的列表）
    concepts = list(dict.fromkeys(concepts))
    n = len(concepts)

    # 1. 编码全部概念
    texts = [CONCEPT_DESC.get(c, c) for c in concepts]
    vecs = eye.encode_all(texts)
    if vecs is None:
        # char 兜底模式：按字符重合算相似度
        if verbose:
            print("[info] char 模式（无向量后端）：用字符重合度近似，仅作演示")
        sims = _char_similarity_matrix(concepts)
    else:
        sims = _cosine_matrix(vecs)

    # 2. 每节点选 top_k 最近邻（np.argsort 批量排序，万级概念不卡）
    edges = {}
    order_all = np.argsort(-sims, axis=1)
    for i in range(n):
        taken = 0
        for j in order_all[i]:
            if i == j:
                continue
            sim = float(sims[i, j])
            if sim < sim_min:
                continue
            a, b = min(i, j), max(i, j)
            key = (a, b)
            if key not in edges:
                edges[key] = sim
                taken += 1
            if taken >= top_k:
                break

    # 3. 组装图
    nodes = []
    for i, c in enumerate(concepts):
        nodes.append({
            "id": gen_id("N"),
            "name": c,
            "type": "leaf",
            "content": CONCEPT_DESC.get(c, ""),
            "source": "pretrained",          # 标记：出生自预训练
            "tags": [c],
            "confidence": 0.8,
            "weight": 0.5,
            "usage_count": 0,
            "last_active": "",
            "status": "active",
            "importance": 0.3,               # 预训练常识节点给个基础重要性
            "excitation": 0.0,
            "created_at": "",
            "relay_hits": 0, "relay_value": None, "endpoints": None,
        })

    edge_list = []
    for (a, b), sim in edges.items():
        edge_list.append({
            "id": gen_id("E"),
            "source_id": nodes[a]["id"],
            "target_id": nodes[b]["id"],
            "relation": "语义近邻",
            "length": round((1.0 - sim) * 3.0, 3),   # 相似→边短→关联强
            "hits": 0,                                 # 预训练边也要过事实验证
            "created_at": "",
        })

    data = {
        "meta": {
            "version": "2.0.0",
            "kind": "pretrained_skeleton",
            "eye_mode": eye.mode,
            "concept_count": n,
            "edge_count": len(edge_list),
            "note": "出生即懂：向量语义骨架，后续对话经验往上长；"
                    "预训练边 hits=0，不被思考路径走到会衰退（事实验证）",
        },
        "nodes": nodes,
        "edges": edge_list,
    }

    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        if verbose:
            print(f"[done] 骨架已生成: {out}")
    elif verbose:
        print("[done] 骨架已生成（内存返回，未落盘）")

    if verbose:
        print(f"       概念 {n} 个，边 {len(edge_list)} 条（top_k={top_k}, sim_min={sim_min}）")
        # 顺手打印每节点最近邻，方便检查骨架质量
        for i, c in enumerate(concepts):
            top = [(concepts[j], round(float(sims[i, j]), 3))
                   for j in order_all[i][1:top_k + 1] if float(sims[i, j]) >= sim_min]
            if top:
                print(f"   {c:<6} → {top}")
    return data


def _cosine_matrix(vecs):
    v = np.asarray(vecs, dtype=np.float64)
    norm = np.linalg.norm(v, axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    v = v / norm
    sims = v @ v.T
    return (sims + 1.0) / 2.0          # [-1,1] → [0,1]


def _char_similarity_matrix(concepts):
    """
    字符重合相似度矩阵（numpy 分块向量化）。
    与原纯 Python 版逐字符语义一致：
      hits = sum(1 for ch in a if ch in b)          # 重复字符计多次
      sims[i][j] = hits / max(len(a), len(b), 1)
    分块计算，避免 n×n 稠密矩阵一次性撑爆内存（万级概念可用）。
    """
    n = len(concepts)
    lens = np.array([max(len(c), 1) for c in concepts], dtype=np.float64)

    # counts[i,c]: 词 i 中字符 c 出现次数；present[j,c]: 词 j 是否含字符 c（0/1）
    chars = sorted({ch for c in concepts for ch in c})
    cidx = {ch: k for k, ch in enumerate(chars)}
    C = len(chars)
    counts = np.zeros((n, C), dtype=np.float32)
    present = np.zeros((n, C), dtype=np.float32)
    for i, c in enumerate(concepts):
        for ch in c:
            counts[i, cidx[ch]] += 1
            present[i, cidx[ch]] = 1.0

    sims = np.zeros((n, n), dtype=np.float32)
    BLOCK = 512
    for i0 in range(0, n, BLOCK):
        i1 = min(i0 + BLOCK, n)
        hits = counts[i0:i1] @ present.T            # a 中字符在 b 中出现的个数
        denom = np.maximum(lens[i0:i1, None], lens[None, :])
        block = hits / denom
        # 对角线恒为 1（与 i==j 分支一致）
        for k in range(i1 - i0):
            block[k, i0 + k] = 1.0
        sims[i0:i1] = block
    return sims


def main():
    ap = argparse.ArgumentParser(description="v2.0 预训练骨架生成器")
    ap.add_argument("--eye", default="char", choices=["char", "vector"],
                    help="眼睛模式：char=字符兜底(默认)，vector=向量语义")
    ap.add_argument("--concepts", default=None,
                    help="概念词表文件（每行一个概念）；缺省用内置演示词表")
    ap.add_argument("--out", default="pretrained_skeleton.json", help="输出 JSON 路径")
    ap.add_argument("--top-k", type=int, default=3, help="每节点最近邻数（稀疏度）")
    ap.add_argument("--sim-min", type=float, default=0.30, help="最低相似度门槛")
    args = ap.parse_args()

    if args.concepts and os.path.exists(args.concepts):
        with open(args.concepts, encoding="utf-8") as f:
            concepts = [ln.strip() for ln in f if ln.strip()]
    else:
        concepts = DEMO_CONCEPTS
    # 去重保序（build_skeleton 内部也会做，这里提前去重只是省一次编码）
    concepts = list(dict.fromkeys(concepts))

    eye = SemanticEye(mode=args.eye)
    if args.eye == "vector":
        if eye.encoder is None:
            print("[error] vector 模式需要先配置 encoder，"
                  "详见 semantic_eye.py / 设计思路.md §4")
            sys.exit(1)

    build_skeleton(concepts, eye, top_k=args.top_k,
                   sim_min=args.sim_min, out=args.out)


if __name__ == "__main__":
    main()
