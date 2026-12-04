# -*- coding: utf-8 -*-
"""
v2.1 语义眼睛（SemanticEye）
============================
感受野度量层：节点"看见"刺激的尺子。

v1.x：感受野 = 字符重合度（数相同的字），纯本地、零依赖、看不见同义词，
      而且在中文里噪声很大——"你也睡吧"和"你再看看写的代码…"因为共享几个字就成了邻居。
v2.0：加了可插拔的 token / vector 两种模式，但活图链路从没接上。
v2.1（本次）：默认改成"分词 + 字符二元组 + IDF 加权"，用图自己的语料算权重：
      - 分词用 jieba（已安装；没装则退化为按空白/单字切）
      - 再加字符二元组，保证未登录词（"直播"切不进"直播间"）也能命中
      - 每个 gram 按 IDF 加权：满图都是的"你/的/了"权重趋近于 0，真正的概念词权重高
      - 归一化仍返回 0~1，所以 response_threshold 那套语义不变

v2.2（本次）：新增 mode="graph" —— **不靠 Transformer、也不靠向量**，用
      "词共现图 + 个性化随机游走"来认同义词：
      - 从语料（节点文本 + 可选语料文件）里统计词对共现，算 PPMI 权重建一张词图
      - 刺激进来先在词图上做个性化随机游走（PPR），拿到一批"相关词 + 相关度"
      - 用这批相关词去点节点：直接命中的权重 1.0，靠相关词命中的按相关度打折
      - 于是"开播"能点着写"直播"的节点，靠的是它们在她的语料里一起出现过，
        而不是靠一个预训练向量模型 —— 完全本地、完全可解释（能说出"因为共现"）

各模式一览：
  - mode="char"   ：字符重合率，与 v1.x 行为完全一致（零依赖兜底）
  - mode="token"  ：分词 + 二元组重合率（jieba 可用时用它），不加权
  - mode="idf"    ：同上但按 IDF 加权（默认；需要先 fit(texts)）
  - mode="graph"  ：IDF 加权 + 词共现图随机游走扩展（最接近"理解近义词"，无需模型）
  - mode="vector" ：向量余弦相似度（需要外部 encoder，属于可选外挂，numpy 也懒加载）

设计原则：眼睛只管"度量"，不管图。任何节点都能换眼睛，图本身不动。
"""

import math
import os
import json

# 注意：numpy 只在 vector 模式（可选外挂）里懒加载，主链路保持"标准库 + jieba"。
# jieba 是可选依赖：装了就用，没装就退化成"按空白切 + 单字"
try:
    import jieba
    _HAS_JIEBA = True
except Exception:                                     # pragma: no cover
    _HAS_JIEBA = False


def _is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff"


def load_corpus_lines(paths, min_len=4, strip_prefix=True):
    """读语料文件，返回一行行干净的句子（给词共现图当语料用）。

    会去掉 "[2026-07-21] 我: " 这种前缀——那是对话记录格式，不是内容。
    """
    import os as _os
    import re as _re
    out = []
    for p in paths or []:
        if not _os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if strip_prefix:
                    s = _re.sub(r"^\[[^\]]*\]\s*\S{0,6}\s*[:：]\s*", "", s)
                if len(s) >= min_len:
                    out.append(s)
    return out


def default_tokenize(text):
    """把文本切成 token：优先 jieba；没有 jieba 就按空白切，再退化到单字。"""
    if _HAS_JIEBA:
        return [t.strip() for t in jieba.cut(text) if t.strip()]
    parts = [t for t in text.split() if t]
    if len(parts) <= 1:                      # 中文没有空格，整串会是一个 token
        return [c for c in text if not c.isspace()]
    return parts


class SemanticEye:
    def __init__(self, mode="idf", encoder=None, tokenizer=None,
                 idf_smooth=1.0, use_bigrams=True,
                 walk_damping=0.85, walk_hops=2, walk_top=12,
                 ppmi_min=0.0, max_degree=30, expand_weight=0.8, unknown_top=4):
        assert mode in ("char", "token", "idf", "graph", "vector"), f"未知模式: {mode}"
        if mode == "vector":
            assert encoder is not None, "vector 模式必须传 encoder"
        self.mode = mode
        self.encoder = encoder
        self.tokenizer = tokenizer or default_tokenize
        self.idf_smooth = idf_smooth
        self.use_bigrams = use_bigrams
        # —— 词共现图（graph 模式）参数 ——
        self.walk_damping = walk_damping        # 随机游走的返回概率（PPR）
        self.walk_hops = walk_hops              # 游走跳数（同时决定候选规模）
        self.walk_top = walk_top                # 每个刺激最多取多少个相关词
        self.ppmi_min = ppmi_min                # 共现强度低于它的词对不进图（0=保留所有正 PMI）
        self.max_degree = max_degree            # 每个词最多保留多少个最强邻居（给图规模封顶）
        self.expand_weight = expand_weight      # 相关词命中的最大折扣（1.0=与直接命中同权）
        self.unknown_top = unknown_top           # 刺激词不在图里时，取最强的几个共现词当替身
        self._term_graph = {}                   # term -> {neighbor: ppmi 权重}
        self._term_df = {}                      # term -> 文档频率（算 idf 用）
        self._expand_cache = {}                 # stimulus -> [(gram, 权重)]
        self._stim_w_cache = {}                 # stimulus -> (gram 权重表, 分母)，P1 预计算
        self._cache = {}          # text -> 向量（vector 模式）
        self._gram_cache = {}     # text -> gram 列表（token / idf 模式）
        self._gramset_cache = {}  # text -> frozenset(gram)，省掉每次 set() 构造
        self._idf = {}            # gram -> idf 权重（idf 模式，fit 之后才有）
        self._df = {}             # gram -> 出现在多少个节点里
        self._max_idf = 1.0       # 未知 gram 的兜底权重（预计算，别在热路径里 max()）
        self._fitted_docs = 0

    # ---------------- 编码（vector 模式） ----------------
    def encode(self, text):
        """单条文本 → 向量；非 vector 模式返回 None。"""
        if self.mode != "vector":
            return None
        if not text:
            return None
        if text not in self._cache:
            self._cache[text] = self.encoder([text])[0]
        return self._cache[text]

    def encode_all(self, texts):
        """批量编码（预训练骨架生成用），保持与 encode 顺序一致。"""
        if self.mode != "vector":
            return None
        import numpy as np                     # 只有 vector 模式才需要 numpy
        missing = [t for t in texts if t and t not in self._cache]
        if missing:
            vecs = self.encoder(missing)
            for t, v in zip(missing, vecs):
                self._cache[t] = v
        return np.array([self._cache[t] for t in texts])

    # ---------------- gram（token / idf 模式） ----------------
    def grams(self, text):
        """文本 → gram 列表：分词结果 + 相邻汉字二元组（带缓存）。"""
        if not text:
            return []
        cached = self._gram_cache.get(text)
        if cached is not None:
            return cached
        gs = [t for t in self.tokenizer(text) if t]
        if self.use_bigrams:
            chars = [c for c in text if _is_cjk(c)]
            gs += [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
        self._gram_cache[text] = gs
        return gs

    def gramset(self, text):
        """文本 → gram 集合（带缓存）。热路径里用这个，别每次 set(grams())。"""
        cached = self._gramset_cache.get(text)
        if cached is None:
            cached = frozenset(self.grams(text))
            self._gramset_cache[text] = cached
        return cached

    def fit(self, texts):
        """
        用一批节点文本统计每个 gram 的文档频率，算出 IDF 权重。
        idf(g) = log((N + smooth) / (df(g) + smooth)) + 1   —— 恒正，且常见 gram 趋近 0
        """
        df = {}
        n = 0
        for t in texts:
            if not t:
                continue
            n += 1
            for g in self.gramset(t):
                df[g] = df.get(g, 0) + 1
        self._df = df
        self._fitted_docs = n
        s = float(self.idf_smooth)
        self._idf = {g: math.log((n + s) / (d + s)) + 1.0 for g, d in df.items()}
        self._max_idf = max(self._idf.values()) if self._idf else 1.0
        self._stim_w_cache.clear()          # idf 变了，刺激侧权重表作废
        return self

    def idf(self, gram):
        """未知 gram 按"最稀有"处理（权重取已见 gram 的最大值，已预计算）。"""
        if not self._idf:
            return 1.0
        return self._idf.get(gram, self._max_idf)

    def export_fit(self):
        """把 fit 结果导出成可缓存的小字典（存盘用）。"""
        return {"docs": self._fitted_docs, "df": self._df}

    def load_fit(self, data):
        """从 export_fit() 的结果恢复 IDF（省掉每次启动重新分词）。"""
        df = {g: int(v) for g, v in (data.get("df") or {}).items()}
        n = int(data.get("docs") or 0)
        self._df, self._fitted_docs = df, n
        s = float(self.idf_smooth)
        self._idf = {g: math.log((n + s) / (d + s)) + 1.0 for g, d in df.items()}
        self._stim_w_cache.clear()
        return self

    # ---------------- 词共现图（graph 模式：不靠 Transformer，也不靠向量） ----------------
    def build_term_graph(self, texts, extra_texts=None, window=0):
        """从语料统计词对共现，建一张带 PPMI 权重的词图。

        只统计"词"（jieba token，长度≥2），不统计二元组——不然词表会炸。
        window>0 时只连窗口内的词对（更贴近"局部共现"），0 = 整段文本内两两共现。
        PPMI = max(0, log( p(a,b) / (p(a)p(b)) ))：一起出现得越频繁、单个词越罕见，关联越强。
        """
        pair = {}
        term_df = {}
        occ = {}
        n_docs = 0
        n_terms = 0
        for t in list(texts) + list(extra_texts or []):
            if not t:
                continue
            n_docs += 1
            toks = []
            for tok in self.tokenizer(t):
                tok = tok.strip()
                if len(tok) < 2:
                    continue
                if not any(("\u4e00" <= c <= "\u9fff") or c.isalnum() for c in tok):
                    continue
                toks.append(tok)
            n_terms += len(toks)
            for tok in toks:                       # 出现次数（PPMI 的分母要用它，不能用文档频率）
                occ[tok] = occ.get(tok, 0) + 1
            uniq = sorted(set(toks))
            for tok in uniq:
                term_df[tok] = term_df.get(tok, 0) + 1
            if window and window > 0:
                for i, a in enumerate(toks):
                    for b in toks[i + 1:i + 1 + window]:
                        if a == b:
                            continue
                        key = (a, b) if a <= b else (b, a)
                        pair[key] = pair.get(key, 0) + 1
            else:
                for i, a in enumerate(uniq):
                    for b in uniq[i + 1:]:
                        pair[(a, b)] = pair.get((a, b), 0) + 1

        total = sum(pair.values()) or 1
        n_terms = n_terms or 1
        graph = {}
        for (a, b), c in pair.items():
            pa, pb = occ[a] / n_terms, occ[b] / n_terms
            pmi = math.log((c / total) / (pa * pb + 1e-12) + 1e-12)
            if pmi < self.ppmi_min:
                continue
            graph.setdefault(a, {})[b] = round(pmi, 4)
            graph.setdefault(b, {})[a] = round(pmi, 4)
        # 每个词只保留最强的 max_degree 个邻居，给图规模封顶
        if self.max_degree and self.max_degree > 0:
            graph = {k: dict(sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))[:self.max_degree])
                     for k, v in graph.items()}
        self._term_graph = {k: v for k, v in graph.items() if v}
        self._term_df = term_df
        return {"terms": len(term_df),
                "edges": sum(len(v) for v in self._term_graph.values()) // 2,
                "docs": n_docs}

    def save_term_graph(self, path):
        data = {"version": 1, "n_docs": self._fitted_docs,
                "terms": self._term_df, "graph": self._term_graph}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def load_term_graph(self, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self._term_df = {k: int(v) for k, v in (data.get("terms") or {}).items()}
        self._term_graph = {k: {kk: float(vv) for kk, vv in (v or {}).items()}
                            for k, v in (data.get("graph") or {}).items()}
        return data

    def related(self, term, hops=None, top=None):
        """个性化随机游走：从 term 出发在词图上扩散，返回 [(相关词, 相关度 0~1)]。

        走的是"共现路"：开播 →（一起出现过）→ 直播/主播/弹幕。
        这就是不用向量模型也能认同义词的办法——而且能说清"为什么算相关"。
        """
        hops = self.walk_hops if hops is None else hops
        top = self.walk_top if top is None else top
        if not self._term_graph or term not in self._term_graph:
            return []
        scores = {term: 1.0}
        frontier = {term: 1.0}
        for _ in range(max(1, hops)):
            nxt = {}
            for t, w in frontier.items():
                for nb, ew in self._term_graph.get(t, {}).items():
                    if nb in scores:                 # 走过的词不再回头，避免把刺激词自己算进来
                        continue
                    nxt[nb] = nxt.get(nb, 0.0) + w * ew * self.walk_damping
            if not nxt:
                break
            for k, v in nxt.items():
                scores[k] = scores.get(k, 0.0) + v
            frontier = nxt
        scores.pop(term, None)
        if not scores:
            return []
        mx = max(scores.values())
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
        return [(k, round(v / mx, 4)) for k, v in ranked]

    def expand(self, stimulus):
        """刺激 → [(gram, 权重)]：直接命中的 gram 权重 1.0，靠相关词命中的按相关度打折。"""
        cached = self._expand_cache.get(stimulus)
        if cached is not None:
            return cached
        out = {}
        for g in self.grams(stimulus):
            out[g] = 1.0
        for t in self.tokenizer(stimulus):
            t = t.strip()
            if len(t) < 2:
                continue
            for rel, sc in self.related(t):
                w = round(sc * self.expand_weight, 4)
                if w > out.get(rel, 0.0):
                    out[rel] = w
        items = sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))
        self._expand_cache[stimulus] = items
        return items

    # ---------------- 度量 ----------------
    def stimulus_weights(self, stimulus):
        """graph 模式：刺激 → (gram 权重表, 分母)。只依赖刺激，整轮复用（P1，2026-10-18）。

        与原来逐节点重算的逻辑逐项等价：
          direct = 刺激自身的 gram（过 known 闸），权重 idf
          rel    = 相关词（expand 里 ew<1 的部分，过 known 闸），权重 idf×ew×scale
          scale  = expand_weight × direct_mass / rel_raw（direct_mass>0 时）
          total  = direct_mass × (1+expand_weight)
        纯近义（direct_mass==0）：只取 unknown_top 个最强相关词，scale=1，total=它们的权重和。
        收益：42,726 个节点原来各算一遍这些量（还各调几十次 idf()），现在一次。
        """
        cached = self._stim_w_cache.get(stimulus)
        if cached is not None:
            return cached
        known = (lambda g: True) if not self._idf else (lambda g: g in self._idf)
        direct = [g for g in self.grams(stimulus) if known(g)]
        rel = [(g, ew) for g, ew in self.expand(stimulus) if ew < 1.0 and known(g)]
        direct_mass = sum(self.idf(g) for g in direct)
        weights = {}
        if direct_mass > 0:
            rel_raw = sum(self.idf(g) * ew for g, ew in rel)
            scale = (self.expand_weight * direct_mass / rel_raw) if rel_raw > 0 else 0.0
            total = direct_mass * (1.0 + self.expand_weight)
            for g in direct:
                weights[g] = weights.get(g, 0.0) + self.idf(g)
            for g, ew in rel:
                weights[g] = weights.get(g, 0.0) + self.idf(g) * ew * scale
        else:
            rel = sorted(rel, key=lambda kv: (-self.idf(kv[0]) * kv[1], kv[0]))[:self.unknown_top]
            if not rel:
                self._stim_w_cache[stimulus] = ({}, 0.0)
                return {}, 0.0
            total = sum(self.idf(g) * ew for g, ew in rel)
            for g, ew in rel:
                weights[g] = weights.get(g, 0.0) + self.idf(g) * ew
        if total <= 0:
            weights, total = {}, 0.0
        self._stim_w_cache[stimulus] = (weights, total)
        return weights, total

    def measure(self, stimulus, node_text):
        """
        刺激 vs 节点感受野文本 → 相似度 [0,1]。
        char  ：hits / len(stimulus)，与 v1.x 完全一致
        token ：命中的 gram 数 / 刺激的 gram 数
        idf   ：命中的 gram 的 IDF 权重和 / 刺激的 IDF 权重和（没 fit 就等价 token）
        vector：余弦相似度映射 (cos+1)/2
        """
        if not stimulus or not node_text:
            return 0.0

        if self.mode == "char":
            hits = sum(1 for ch in stimulus if ch in node_text)
            return hits / len(stimulus)

        if self.mode == "vector":
            import numpy as np                 # 只有 vector 模式才需要 numpy
            a = self.encode(stimulus)
            b = self.encode(node_text)
            if a is None or b is None:
                return 0.0
            denom = float(np.linalg.norm(a) * np.linalg.norm(b))
            if denom == 0.0:
                return 0.0
            return (float(np.dot(a, b) / denom) + 1.0) / 2.0

        # graph：IDF 加权 + 词共现图相关词扩展
        #
        # 归一化要点（第一版在这里翻过车）：不能让"相关词"的质量盖过直接命中，
        # 否则一个词的相关词越多、它自己的命中率反而越低（实测"吉他"的响应池
        # 从 313 个掉到 0 个）。做法是把相关词的权重整体压到 expand_weight 倍
        # 直接命中质量以内：
        #   总分母 = 直接质量 × (1 + expand_weight)
        #   于是"完全直接命中"永远得 1/(1+expand_weight)（默认 0.556，稳过阈值），
        #   而"只靠相关词命中"最多得 expand_weight/(1+expand_weight)（默认 0.44，
        #   也过阈值，但必须覆盖住相关词的大部分质量才行）。
        if self.mode == "graph":
            weights, total = self.stimulus_weights(stimulus)
            if total <= 0:
                return 0.0
            hit = 0.0
            for g in self.gramset(node_text):
                w = weights.get(g)
                if w:
                    hit += w
            return min(1.0, hit / total)

        # token / idf
        s_grams = self.grams(stimulus)
        if not s_grams:
            return 0.0
        n_grams = self.gramset(node_text)
        if self.mode == "idf" and self._idf:
            total = hit = 0.0
            for g in s_grams:
                w = self.idf(g)
                total += w
                if g in n_grams:
                    hit += w
            return (hit / total) if total > 0 else 0.0
        hits = sum(1 for g in s_grams if g in n_grams)
        return hits / len(s_grams)

    def similarity(self, a_text, b_text):
        """两条文本之间的相似度（预训练骨架生成用）。"""
        return self.measure(a_text, b_text)

    def info(self):
        return {"mode": self.mode, "jieba": _HAS_JIEBA,
                "fitted_docs": self._fitted_docs,
                "vocab": len(self._idf),
                "term_graph": (len(self._term_graph),
                               sum(len(v) for v in self._term_graph.values()) // 2),
                "gram_cache": len(self._gram_cache)}


# 便捷工厂：直接得到一个默认眼睛（v2.1 起默认 idf，没 fit 时等价 token）
def default_eye():
    return SemanticEye(mode="idf")


if __name__ == "__main__":
    # 模块自检：同一批节点文本，比较几种眼睛的分辨力
    texts = [
        "直播弹幕经常在直播间发弹幕",
        "你也睡吧",
        "你再看看写的代码里有没有一个叫话的系统在说话呢",
        "画图绘画想学点绘画技巧",
        "开播提醒我要去看主播",
        "开播前先看看直播预告",
    ]
    for mode in ("char", "token", "idf", "graph"):
        eye = SemanticEye(mode=mode)
        eye.fit(texts)
        if mode == "graph":
            eye.build_term_graph(texts, window=0)
            print(f"graph 词图: {eye.info()['term_graph']}  「开播」的相关词: {eye.related('开播')}")
        scores = [round(eye.measure("开播", t), 3) for t in texts]
        print(f"{mode:6s} 刺激'开播' → {scores}")
    print("说明：char/token/idf 都点不着写「直播」的那句；graph 模式靠共现能把「开播」连到「直播」。")
