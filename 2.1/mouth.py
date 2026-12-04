# -*- coding: utf-8 -*-
"""
「嘴」· 检索式表达层（v0.1，2026-10-14）
=========================================
为什么要有它：话系统原来的内容层是 `blabber()`——把激活池里的节点名串起来，
所以她说出来像报菜名（"深海…直播簇…我自己"）。要说得像句话，常见做法是接一个
语言模型；**本项目不走那条路**：这里用"她自己语料里的原话"来接住此刻的激活池。

原理（全是节点式操作，没有模型、没有训练、不联网）：
  1. 索引：把 `lulu_full_corpus.txt` 里她（和主理人）说过的句子建成候选句库
  2. 检索：把本轮激活池里最强的几个节点名拼成"此刻在想什么"，
     用同一只眼睛（graph 模式 = IDF + 词共现图随机游走）给候选句打分
  3. 挑选：分数过线 + 长度合适 + 不与最近说过的重复 → 就是这句
  4. 落痕：返回这句话命中的激活节点（used_ids），反应回灌那套学习钩子照旧生效
     —— 说出来的话照样会改变她自己的边，学习仍然发生在图里。

用法：
    from mouth import RetrievalMouth
    m = RetrievalMouth(eye).build(eye, corpus_paths)
    got = m.speak(pool)        # pool=[(node_id, name), ...]，能量从高到低
    if got: print(got["said"], got["evidence"])
"""

import hashlib
import json
import os
import random
import re
from collections import Counter
from datetime import datetime

import config
import intent

try:
    import jieba.posseg as _pseg        # 只用来给"概念词"做词性过滤（B，2026-10-18）
except Exception:                        # noqa: BLE001
    _pseg = None

# 这些词性不是概念：动词/副词/代词/介词/连词/助词/数词/量词/语气/拟声/标点
_POS_DROP = ("v", "vd", "d", "r", "p", "c", "u", "m", "q", "y", "o", "x", "w", "h", "k", "g")


def _pos_of(tok):
    """给一个词打词性；切不开（不是单一词）就返回空，保守放行。"""
    if _pseg is None:
        return ""
    try:
        parts = list(_pseg.cut(tok))
    except Exception:                     # noqa: BLE001
        return ""
    if len(parts) == 1 and parts[0].word == tok:
        return parts[0].flag
    return ""


def _pos_keep(tok):
    f = _pos_of(tok)
    if not f or f in ("vn", "an"):        # 名动词/形名词当名词用（回响、觉醒）
        return True
    return not f.startswith(_POS_DROP)

try:
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
_PREFIX = re.compile(r"^\[(?P<date>[^\]]*)\]\s*(?P<who>[^:：]{0,8})\s*[:：]\s*(?P<text>.*)$")
# 不像"她想说的话"的句子：指令/要求/系统提示（这些是从我这边发过去的任务描述）
_INSTRUCTION_HINTS = ("用一句话", "保持人设", "作为桌宠", "简短一点", "请回答", "要求：",
                      "任务：", "你现在是", "请你", "帮我", "不要聊天", "测试一下")
# 系统/工具输出：评测基线抓到过她说出「每日备份已完成，源文件存在…」——这类必须挡掉
_SYSTEM_HINTS = ("已成功", "已完成", "源文件", "备份", "路径", "目录", "命令行", "报错",
                 "Traceback", "Error", "python ", ".py", ".json", ".exe", "C:\\", "D:\\",
                 "E:\\", "参数", "脚本", "端口", "进程", "复制到", "写入")

# 命令式开头（B，2026-10-18）：这些是**对她下的要求**，不是她会说的话。
# 只认句首/短句，避免误伤"父母不会再给我买下一瓶"这种叙述（实测宽规则会误杀 115 条）。
_IMPERATIVE_START = ("删掉", "删除", "打开", "关掉", "安装", "下载", "运行", "执行",
                     "检查", "修改", "重启", "推荐", "写一个", "查一下", "看看", "跑一下",
                     "弄一下", "发一下", "把")
_IMPERATIVE_PREFIX = ("帮我", "给我", "请你", "你去", "你把", "你先", "你快", "你别", "你再")
# 以这些收尾的多是陈述/疑问，不是命令（"安装好了呢"）
_STATEMENT_TAIL = ("了", "呢", "吗")


def _looks_command(text):
    t = (text or "").strip()
    if not t or len(t) > 24:          # 长句多半是叙述
        return False
    if t.endswith(_STATEMENT_TAIL):
        return False
    return t.startswith(_IMPERATIVE_START) or t.startswith(_IMPERATIVE_PREFIX)


def _looks_fragment(text, all_texts):
    """截断碎片：以省略号收尾，去掉省略号后是句库里另一句的严格前缀。

    例：「我想要……」是「我想要个吉他帅哥」被截断的产物（8/24 导入时切坏的）。
    不做通用"短句=碎片"判断——「不好笑……」这类完整情绪句要留着。
    """
    if not text.endswith(("……", "...")):
        return False
    base = text.rstrip("…. ")
    if not (3 <= len(base) <= 10):
        return False
    return any(o != text and o.startswith(base) and len(o) >= len(base) + 2
               for o in all_texts)


def load_lines(paths):
    """读语料，返回 [(说话人, 句子)]。说话人用来优先挑"她自己的口吻"。"""
    out = []
    for p in paths or []:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for raw in f:
                s = raw.strip()
                if not s:
                    continue
                m = _PREFIX.match(s)
                if m:
                    out.append((m.group("who").strip(), m.group("text").strip()))
                else:
                    out.append(("", s))
    return out


class RetrievalMouth:
    def __init__(self, eye, min_len=4, max_len=None, min_score=None,
                 history_size=60, prefer_speaker="露露", min_direct=1):
        self.eye = eye
        self.min_len = min_len
        self.max_len = max_len if max_len is not None else getattr(config, "TALK_MOUTH_MAX_LEN", 48)
        self.min_score = min_score if min_score is not None else getattr(config, "TALK_MOUTH_MIN_SCORE", 0.22)
        # B（2026-10-18）：她自己那一侧的话只占语料 1/3，门槛再按 0.28 卡会把她自己逼哑。
        # 0.18 不是拍的：只留她这一侧时，深海最高 0.192（她自己那句"…接下来做深海回响…"），
        # 再高一点她就会被人类那句"把代码补充好"顶包。人类那一侧仍用 min_score。
        self.own_min_score = getattr(config, "TALK_MOUTH_OWN_MIN_SCORE", self.min_score)
        self.min_direct = min_direct
        self.strong_score = getattr(config, "TALK_MOUTH_STRONG", 0.45)
        self.speaker_only = getattr(config, "TALK_MOUTH_SPEAKER_ONLY", True)
        self.history_size = history_size
        self.prefer_speaker = prefer_speaker
        # 口吻权重：她自己的语料 = 1.0；检索回流的正经语料降权，只在没别的话可说时才上。
        # （不降权的话，新闻标题短、概念词密度高，会把她说话的口吻整个带成播报腔）
        self.retr_weight = getattr(config, "TALK_MOUTH_RETRIEVAL_WEIGHT", 0.45)
        self.retr_fallback_only = getattr(config, "TALK_MOUTH_RETRIEVAL_FALLBACK_ONLY", True)
        self._retr = set()         # 只来自检索回流的句子
        self._human = set()        # 语料里"人类那一侧"说过的话（自己说的优先，见 speak）
        self.lines = []            # [(text, weight)]
        self._hist_path = os.path.join(HERE, getattr(config, "TALK_MOUTH_HISTORY", "mouth_history.json"))
        self._history = self._load_history()
        self.built = False

    # ---------------- 建库 ----------------
    def build(self, paths=None, verbose=True, graph=None):
        if paths is None:
            # 语料文件要不要直接进句库（v2.8 默认：不要）。
            # 为什么：文件里的句子没有节点、没有 importance，**遗忘管不到它**——
            # 我告诉她少说某句话、她的在意程度也降了，可那句话还躺在文件里照样能说出来。
            # 改成"语料先入图再让她说"，她说的每一句才都能追溯到一条会衰减、会休眠的记忆。
            use_files = getattr(config, "TALK_MOUTH_USE_CORPUS_FILES", False)
            paths = [os.path.join(HERE, p) if not os.path.isabs(p) else p
                     for p in getattr(config, "EYE_CORPUS_FILES", ["lulu_full_corpus.txt"])] \
                if use_files else []
        raw = load_lines(paths)
        own_texts = {t for _w, t in raw}          # 她自己的语料 = 口吻基准
        retr_texts = set()
        human_texts = set()                       # 语料里"人类那一侧"说的话（B，见下）
        own_graph = set()                         # 她那一侧说的话
        if graph is not None:
            # 句库也要吃"她自己的记忆"：对话节点 + 检索回流的经验节点。
            # 数据越多，她能自己说出来的话就越多（模板用得越少）。
            src = set(getattr(config, "GAP_SOURCES", ("对话", "检索")))
            floor = getattr(config, "TALK_MOUTH_MIN_IMPORTANCE", 0.12)
            for n in graph.nodes.values():
                if n.get("source") in src:
                    # 她自己"忘了"的东西不该还能脱口而出：休眠/重要性跌破地板的节点
                    # 不进句库。这样"冷场反馈 → 边变长 → 维护轮衰减 → 休眠"这条她自己的
                    # 通路，才真的能让她少说某句话，而不是靠我加词表拦。
                    # 2026-10-18 修：休眠标记是 status=="dormant"，不是 n.get("dormant")——
                    # 这正是 §38.4 第 2 条记过的坑，我只在统计脚本里改过，嘴边漏掉了。
                    if n.get("status") == "dormant" or float(n.get("importance", 1.0)) < floor:
                        continue
                    t = (n.get("name") or "").strip()
                    if t:
                        raw.append((self.prefer_speaker, t))
                        if n.get("source") == "检索":
                            retr_texts.add(t)
                        # 说话人只在 tags 里（source 两侧都是"对话"）。语料里「露露」是
                        # 提要求的那一侧、「我」是回答的那一侧——保留下来，自己说的优先。
                        tg = set(n.get("tags") or [])
                        if tg & set(getattr(config, "TALK_MOUTH_HUMAN_TAGS", ("露露",))):
                            human_texts.add(t)
                        elif tg & set(getattr(config, "TALK_MOUTH_OWN_TAGS", ("我",))):
                            own_graph.add(t)
        self._human = human_texts - own_graph     # 两边都说过就算她自己的
        self._retr = retr_texts - own_texts       # 同一句她自己也说过，就算她的
        keep = []
        # 黑名单与语料闸门共用一张表：句库是从她的人设语料 + 记忆节点长出来的，
        # 语料里本来就带荤话（基线抓到过"顶到子宫口"），所以句库这一层也必须过一遍。
        try:
            from corpus_gate import bad_words
            bad = bad_words()
        except Exception:                                  # noqa: BLE001
            bad = list(getattr(config, "CORPUS_BLOCK_WORDS", ()) or ())
        self._bad = [w for w in bad if len(str(w)) >= 2]   # 单字词太宽，句库这层不用
        for who, text in raw:
            if not (self.min_len <= len(text) <= self.max_len):
                continue
            if "http" in text or "```" in text:          # 网址/代码块不是话
                continue
            if re.search(r"[A-Za-z0-9]{5,}", text):      # 视频号/编号/型号串也不是话
                continue                                 # （基线里她挑到过"BV1Eb411u7Fw这个吗"）
            if text.startswith(("http", "{", "[", "-")) or text.count("|") >= 2:
                continue
            if any(h in text for h in _INSTRUCTION_HINTS):   # 指令句不是她想说的话
                continue
            if any(h in text for h in _SYSTEM_HINTS):        # 系统/工具输出更不是
                continue
            if any(w in text for w in self._bad):            # 荤话/脏话不许进句库
                continue
            if self.speaker_only and who and self.prefer_speaker and who != self.prefer_speaker:
                continue                    # 只留她自己说的（基线抓到过她说出我的系统提示）
            keep.append((text, self.retr_weight if text in self._retr else 1.0))

        # B（2026-10-18）：命令句与截断碎片挡在句库外（**不删记忆**，只是不拿去说）。
        # 命令：语料里"露露"是提要求的那一侧（"删掉我刚下载的文件"），被当成她的原话说过；
        # 碎片：「我想要……」是「我想要个吉他帅哥」被切坏的产物，实测拿来答"吉他"。
        cmd_n = frag_n = 0
        if getattr(config, "TALK_MOUTH_DROP_COMMANDS", True):
            n0 = len(keep)
            keep = [(t, w) for t, w in keep if not _looks_command(t)]
            cmd_n = n0 - len(keep)
        if getattr(config, "TALK_MOUTH_DROP_FRAGMENTS", True):
            all_texts = [t for t, _w in keep]
            n0 = len(keep)
            keep = [(t, w) for t, w in keep if not _looks_fragment(t, all_texts)]
            frag_n = n0 - len(keep)

        # 去重（同一句话说多次只留一条，权重取最大）
        uniq = {}
        for text, w in keep:
            uniq[text] = max(uniq.get(text, 0.0), w)
        self.lines = sorted(uniq.items(), key=lambda kv: (-kv[1], kv[0]))
        self._line_index = None           # P2：惰性建——谁先说谁付一次，不说话的脚本不白付
        self.built = True
        if verbose:
            print(f"嘴: 句库 {len(self.lines)} 句"
                  f"（来自 {len(raw)} 行语料，优先「{self.prefer_speaker}」口吻，"
                  f"其中 {len(self._retr)} 句来自检索（参考语料已按 source=资料 挡在句库外）；"
                  f"挡掉命令 {cmd_n} / 碎片 {frag_n}）")
        return self

    # ---------------- 句库索引（P2，2026-10-18） ----------------
    def _build_line_index(self):
        """把每句的 grams、每个 gram 的 idf、整句质量、哈希一次算好。

        起因：一次说话要对 5,351 句各调一遍 grams() 和 idf()（实测 121,782 次 idf 查找），
        稳态 1.07s；这些都是静态量，没有理由每次重算。
        """
        idx = []
        for text, weight in self.lines:
            grams = self.eye.grams(text)
            gw = [(g, self.eye.idf(g)) for g in grams]
            idx.append((text, weight, gw, sum(w for _g, w in gw), self._hash(text)))
        self._line_index = idx
        self._df = None                   # df 从新索引重建
        return idx

    def _ensure_index(self):
        """lines 被外部改过（测试/探针）就重建；正常路径直接用建库时的索引。"""
        idx = getattr(self, "_line_index", None)
        if idx is None or len(idx) != len(self.lines):
            return self._build_line_index()
        return idx

    # ---------------- 说话 ----------------
    def speak(self, pool, top_nodes=8, top_terms=10, candidates=5, rng=None,
              stimulus=None):
        """给激活池挑一句话。返回 dict 或 None（挑不出来就交给原来的 blabber）。

        stimulus（2026-10-18 新增）：主人这一句原话。给了就开**意图闸**——
        被提问时优先挑"像回答"的句子（按疑问类型：怎么样要评价、为什么要原因…），
        被命令时优先挑应答型（好/收到/我去/已经…）。挑不出来就退回原排序，
        宁可答得松，也不能把嘴堵死。规则在 intent.py，不用向量。
        """
        if not self.built or not pool:
            return None
        items = [(str(i), str(n)) for i, n in pool if str(n).strip()]
        if not items:
            return None

        # ① 把激活池压成"此刻在想什么"的一组词（越靠前的节点越重，罕见词加权），
        #    并在词图上把这一组词**一次性**扩展成"当前概念集"（只算一次，不每句都算）
        terms = self._query_terms(items, top_nodes, top_terms)
        if not terms:
            return None
        query = " ".join(terms)
        weights = {}                                  # gram -> 当前概念的权重
        for g, ew in self.eye.expand(query) if self.eye.mode == "graph" else \
                [(g, 1.0) for g in self.eye.grams(query)]:
            weights[g] = max(weights.get(g, 0.0), self.eye.idf(g) * ew)
        if not weights:
            return None

        # ② 以"句子"为主体打分：这句话有多少质量落在当前概念上（0~1）
        #    只做一次 gram 查表，不做逐句的词图扩展——不然 6500 句要跑几十秒
        terms_set = set(terms)                 # 只认"当前概念词"本身
        # 收紧闸门：句子必须碰到**最靠前那几个概念词**里的至少一个。
        # 起因：词表涨到 12 万后激活面变宽，「句子带概念词」从 3~4/7 掉到 1/7——
        # 她挑中的句子只沾到了概念集里的边缘词（"一个一个尝试"），跟刺激本身没关系。
        must = terms[:3] if getattr(config, "TALK_MOUTH_MUST_TOP", True) else []
        scored = []
        # 两趟：第一趟必须碰到最靠前的概念词（答得准）；一句都挑不出来才退回原闸门
        # （宁可答得松一点，也不让有经历的概念说出"我没什么经验"这种假话）。
        for must_terms in ((must, []) if must else ([],)):
            scored = []
            for text, weight, gw, mass, h in self._ensure_index():
                if h in self._history:
                    continue
                if not gw:
                    continue
                hit = 0.0
                exact = 0
                for g, w in gw:                    # P2：idf 已在建库时算好，不再逐句求
                    if g in weights:               # 打分用扩展后的语义质量（含共现相关词）
                        hit += min(w, weights[g])
                    if g in terms_set:             # 但**闸门**只认真的撞上概念词
                        exact += 1
                if mass <= 0 or exact < self.min_direct:
                    continue
                if must_terms and not any(t in text for t in must_terms):
                    continue                       # 没碰到最靠前的概念词 → 这句不算在说她此刻想的事
                s = (hit / mass) * weight
                thr = self.min_score if text in self._human else self.own_min_score
                if s >= thr:
                    scored.append((s, text, exact, text in self._retr, text in self._human))
            if scored:
                break
        if not scored:
            return None
        # C（2026-10-18）：意图闸 —— 被问就找"像回答"的，被命令就找应答型。
        # 和上面两趟"必须碰到最靠前的概念词"同一个思路：先收紧，挑得出来就用，
        # 挑不出来就退回原排序（宁可答得松，也不能把嘴堵死）。
        gated = ""
        if stimulus and getattr(config, "TALK_MOUTH_INTENT_GATE", True):
            ok = [c for c in scored if intent.expected_ok(stimulus, c[1])]
            if ok and len(ok) < len(scored):
                gated = f"，按{intent.explain(stimulus)}从 {len(scored)} 句里挑了 {len(ok)} 句"
                scored = ok
        # B（2026-10-18）：她自己有话说，就不拿"人类那一侧"的话顶包。
        # 起因：「深海」池里的好句子其实是主人的要求（"…直接把代码补充好"），
        # 被她当自己的话说了；而「露露」池里的命令也是同一类。
        if getattr(config, "TALK_MOUTH_OWN_FIRST", True) and self._human:
            own = [c for c in scored if not c[4]]
            if own:
                scored = own
        if self.retr_fallback_only:
            own = [c for c in scored if not c[3]]      # 她自己有话说，就不许新闻腔顶包
            if own:
                scored = own
        scored.sort(key=lambda kv: (-kv[0], -kv[2], len(kv[1]), kv[1]))
        rng = rng or random.Random(self._hash(query))     # 同一情境给同一句，情境变了就换
        # 只在"接近最高分"的句子里随机（≥ 最高分 × 0.75）：
        # 门槛放低后前 5 名可能差三四倍，纯随机会把 0.59 的句子换成 0.15 的。
        top = scored[0][0]
        near = [c for c in scored[:max(1, candidates)] if c[0] >= top * 0.75]
        pick = rng.choice(near or scored[:1])

        used = self._matched_nodes(pick[1], items, set(weights))
        self._remember(pick[1])
        tier = "强" if pick[0] >= self.strong_score else "中"
        return {"said": pick[1],
                "score": round(pick[0], 3),
                "used_ids": used,
                "tier": tier,
                "evidence": f"[{tier}] 命中 {pick[2]} 个概念词、{len(used)} 个激活节点，分数 {pick[0]:.2f}{gated}"}

    def _query_terms(self, items, top_nodes, top_terms, per_node=None):
        """激活池 → 一组代表性词：靠前的节点权重高，罕见词（IDF 高）权重高。

        只取**分词结果**，不取二元组——实测二元组会把长复合名切出"他评/测办/公室"
        这种假词，把检索带偏（"吉他评测办公室" → 概念词应该是"吉他/评测/办公室"）。

        每个**长节点降权**（w / (1 + 0.15·词数)）：不加这个时，一个"列表型"话头会独占概念集——
        实测「宠物」的话头里混进一句"太阳之子，东方神娃，莫麟传奇，数码宝贝，宠物小精灵，
        头文字D…"，它一次吐出 9 个罕见词（世纪/兄弟/历险记/四驱/圣斗士/天眼/头文字/姐妹），
        把「宠物」挤到 10 个概念词里只剩 1 个，句库里 29 句带「宠物」的话全部被压到 0.28 分
        以下 —— 有经验却一句话都说不出来。
        （先试过"每个节点只留 2 个词"，结果把「吉他/露露」能说的话也砍掉了，所以改成降权。）
        另外过滤停用词（知道/这个/不是…）：它们不是概念，却能让"知道啦放心你"这种
        没头没尾的短句擦过闸门拿高分。
        """
        if per_node is None:
            per_node = getattr(config, "TALK_MOUTH_TERMS_PER_NODE", 0)   # 0=不限
        stop = set()
        for item in getattr(config, "MAINTAIN_CLUSTER_STOPWORDS", ()) or ():
            stop.update(x.strip() for x in str(item).split(",") if x.strip())
        # 概念词还要过一道"文档频率闸"：只在**一个**话头里出现过、而且在她的句库里
        # 出现不到 3 次的词，多半是噪声（动画片名单里的"圣斗士/头文字"这类），
        # 不该拿去给句子打分——实测「宠物」的 29 句真话就是被这类词压到 0.28 分以下、
        # 一句都说不出来的。共识（多个话头都出现）或句库常见，才配当概念词。
        df = getattr(self, "_df", None)
        if df is None:
            df = Counter()
            for _t, _w, gw, _m, _h in self._ensure_index():
                for gr in {g for g, _iw in gw}:
                    df[gr] += 1
            self._df = df
        min_df = getattr(config, "TALK_MOUTH_TERM_MIN_DF", 3)
        score = {}
        for rank, (_, name) in enumerate(items[:top_nodes]):
            w = 1.0 / (1.0 + rank)
            toks = [t.strip() for t in self.eye.tokenizer(name) if len(t.strip()) >= 2]
            if not toks:                                  # 切不出词就退回 gram
                toks = [g for g in self.eye.grams(name) if len(g) >= 2]
            toks = sorted({t for t in toks if t not in stop})
            # B（2026-10-18）：概念词只留"东西"，不留动作/代词。
            # 起因：吉他池的前 8 句贡献了 想要/不会/知道 三个动词，must 变成"沾一个动词就算"，
            # 于是「我想要……」擦过关。词性过滤后概念词是 吉他/吉他手/超一流，动词进不来。
            if getattr(config, "TALK_MOUTH_POS_FILTER", True):
                toks = [t for t in toks if _pos_keep(t)]
            if not toks:
                continue
            if per_node:
                toks = toks[:per_node]
            w /= (1.0 + 0.15 * len(toks))                 # 长节点（列表句）降权
            for g in toks:
                if rank > 0 and df.get(g, 0) < min_df and len(toks) > 1:
                    continue                              # 单节点冒出来的生僻词不当概念
                score[g] = score.get(g, 0.0) + w * self.eye.idf(g)
        # 概念词两级排序：**她在句库里真说过**的优先，其余按 IDF 补足。
        # 起因（§37）：吉他/钢琴抽出来的是「办公室/评测/总结」这类拼装概念，
        # 她 5,425 句自己说的话里几乎没这些词 → 5,394 句死在第③关"没撞概念词"。
        # 判据用她自己的语料频次，不是我的直觉。
        ranked = sorted(score.items(),
                        key=lambda kv: (0 if df.get(kv[0], 0) >= 2 else 1, -kv[1], kv[0]))[:top_terms]
        out = [g for g, _ in ranked]
        # 保证"她此刻在想的东西"本身进概念集：池里第一个节点的名字若是个词（2-6 字），
        # 无条件加进去。起因（§36）：吉他/钢琴这类**高频词**在 362 个节点名里反复出现 →
        # IDF 低 → 排不进前 10 → 她的概念集里没有"吉他" → 检索嘴挑不到任何话，
        # 明明池子里 362 个节点全带"吉他"。高频没有被惩罚的理由。
        if items and out:
            # B（2026-10-18）：先剥掉标点再注入——之前把「深海回响？」整串塞进概念集，
            # 它永远撞不上任何句子的 gram，白占一个概念词名额。
            head = re.sub(r"[…\.\s？?！!，,、~～:：;；\"'“”‘’]", "", (items[0][1] or "")).strip()
            if 2 <= len(head) <= 6 and head not in out:
                out = [head] + out[:max(0, top_terms - 1)]
        return out

    def speak_gap(self, words=None, rng=None, keys=None):
        """缺口话的**检索式**实现：从她自己的句库里找出"承认不知道"的原话。

        我只提供检索键（"不知道/说不上来/没聊过/…"），**句子是她数据里本来就有的话**。
        找不到才退回 talk.py 的模板——所以语料/记忆越厚，模板用得越少（基线能量这个比例）。
        排序：先看"承认不知道"的权重，再看命中几个键；若同时提到那个概念词，加权。
        """
        keys = keys or [k.strip() for k in
                        str(getattr(config, "GAP_QUERY_WORDS", "")).split(",") if k.strip()]
        if not self.built or not keys:
            return None
        qset = set(keys)
        concept = next((str(w) for w in (words or []) if w and 1 < len(str(w)) <= 12), "")
        scored = []
        for text, _w in self.lines:
            grams = self.eye.grams(text)
            if not grams:
                continue
            hit_keys = [g for g in grams if g in qset]
            if not hit_keys:
                continue
            mass = sum(self.eye.idf(g) for g in hit_keys)
            if concept and concept in text:
                mass *= 1.5                     # 既承认不知道、又提到那个词 → 优先
            scored.append((mass, len(hit_keys), text))
        if not scored:
            return None
        scored.sort(key=lambda kv: (-kv[0], -kv[1], len(kv[2]), kv[2]))
        rng = rng or random.Random("gap:" + concept)
        pick = rng.choice(scored[:min(5, len(scored))])
        self._remember(pick[2])
        return {"said": pick[2], "score": round(pick[0], 3), "source": "语料",
                "evidence": f"缺口话（语料）命中 {pick[1]} 个承认词"}

    def _matched_nodes(self, text, items, qset):
        """这句话命中了池里哪些节点（名字里的词出现在句子里）→ 学习钩子，最多 3 个。"""
        grams = self.eye.gramset(text)
        hit = []
        for nid, name in items:
            if any(g in grams and g in qset for g in self.eye.grams(name) if len(g) >= 2):
                hit.append(nid)
        return hit[:3]

    # ---------------- 记忆（避免复读） ----------------
    def _hash(self, text):
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]

    def _load_history(self):
        try:
            with open(self._hist_path, encoding="utf-8") as f:
                return list(json.load(f).get("used", []))
        except Exception:
            return []

    def _remember(self, text):
        self._history.append(self._hash(text))
        self._history = self._history[-self.history_size:]
        try:
            with open(self._hist_path, "w", encoding="utf-8") as f:
                json.dump({"used": self._history,
                           "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                          f, ensure_ascii=False)
        except OSError:
            pass

    def info(self):
        return {"lines": len(self.lines), "history": len(self._history),
                "min_score": self.min_score, "max_len": self.max_len}


# ================= Demo =================
if __name__ == "__main__":
    import sys as _sys
    _sys.path.insert(0, HERE)
    from relay_cognition import RelayCognition
    from semantic_eye import SemanticEye, load_corpus_lines

    g = RelayCognition(os.path.join(HERE, config.GRAPH_FILE), relay_gap="auto")
    nids = g.content_nodes()
    texts = [g.node_text(i) for i in nids]
    eye = SemanticEye(mode="graph")
    eye.fit(texts)
    cache = os.path.join(HERE, getattr(config, "EYE_TERM_GRAPH", "term_graph.json"))
    if os.path.exists(cache):
        eye.load_term_graph(cache)
    else:
        eye.build_term_graph(texts, extra_texts=load_corpus_lines(
            [os.path.join(HERE, p) for p in config.EYE_CORPUS_FILES]), window=6)

    mouth = RetrievalMouth(eye).build()
    print(f"嘴: {mouth.info()}")
    for stim in ("吉他", "深海", "模型", "桌宠", "初音"):
        pool = sorted(g.respond_pool(stim).items(), key=lambda kv: -kv[1])
        pool = [(i, g.nodes[i]["name"]) for i, _ in pool]
        got = mouth.speak(pool) if pool else None
        print(f"\n刺激「{stim}」激活 {len(pool)} 个 → " +
              (f"她说：{got['said']}   [{got['evidence']}]" if got else "（挑不出来，退回串节点名）"))
