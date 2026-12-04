# -*- coding: utf-8 -*-
"""
v2.0 语义眼睛（SemanticEye）
============================
感受野度量层：节点"看见"刺激的尺子。

v1.x：感受野 = 字符重合度（数相同的字），纯本地、零依赖、看不见同义词。
v2.0：感受野 = 向量距离（语义重合），可插拔后端，认得"直播/开播"是同一件事。

设计原则：眼睛只管"度量"，不管图。任何节点都能换眼睛，图本身不动。

两种模式：
  - mode="char"   ：字符重合率，与 v1.x 行为完全兼容（默认，零依赖兜底）
  - mode="vector" ：向量余弦相似度映射到 [0,1]，需要传入 encoder
                   encoder: callable(list[str]) -> np.ndarray (n, dim)
                   例如 sentence-transformers 的 encode，或任意 embedding 模型

向量缓存：同一段文本只编码一次（节点文字基本不变，省重复计算）。
"""

import numpy as np


class SemanticEye:
    def __init__(self, mode="char", encoder=None):
        assert mode in ("char", "vector"), f"未知模式: {mode}"
        self.mode = mode
        self.encoder = encoder
        self._cache = {}          # text -> 向量（vector 模式）

    # ---------------- 编码 ----------------
    def encode(self, text):
        """单条文本 → 向量；char 模式返回 None。"""
        if self.mode == "char":
            return None
        if not text:
            return None
        if text not in self._cache:
            self._cache[text] = self.encoder([text])[0]
        return self._cache[text]

    def encode_all(self, texts):
        """批量编码（预训练骨架生成用），保持与 encode 顺序一致。"""
        if self.mode == "char":
            return None
        missing = [t for t in texts if t and t not in self._cache]
        if missing:
            vecs = self.encoder(missing)
            for t, v in zip(missing, vecs):
                self._cache[t] = v
        return np.array([self._cache[t] for t in texts])

    # ---------------- 度量 ----------------
    def measure(self, stimulus, node_text):
        """
        刺激 vs 节点感受野文本 → 相似度 [0,1]。
        char 模式：hits / len(stimulus)，与 v1.x 完全一致。
        vector 模式：余弦相似度映射 (cos+1)/2，[-1,1] → [0,1]。
        """
        if not stimulus or not node_text:
            return 0.0
        if self.mode == "char":
            hits = sum(1 for ch in stimulus if ch in node_text)
            return hits / len(stimulus)
        # vector 模式
        a = self.encode(stimulus)
        b = self.encode(node_text)
        if a is None or b is None:
            return 0.0
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        if denom == 0.0:
            return 0.0
        cos = float(np.dot(a, b) / denom)
        return (cos + 1.0) / 2.0

    def similarity(self, a_text, b_text):
        """两条文本之间的相似度（预训练骨架生成用）。"""
        return self.measure(a_text, b_text)


# 便捷工厂：直接得到一个默认眼睛
def default_eye():
    return SemanticEye(mode="char")
