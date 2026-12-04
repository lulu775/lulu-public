# -*- coding: utf-8 -*-
"""

v2.1 接入层 —— 2.0 主链路 + 2.1 情绪引擎 + 搜索眼，持续成长模式

================================================================

每轮流程：

  刺激 -> RelayCognition.feed()（扩散/生长/回收，2.0 原样）

       -> 图落盘

       -> 情绪读数 read_mood()（唤醒/顺畅/好奇，旁观不写节点）

       -> 调制建议 modulate()

       -> 好奇心高 -> 好奇清单落盘 -> fetch_by_search --curious 主动搜索

v2.2 改造（从「演示脚本」到「持续成长系统」）：

  * 不再每次删除重建图：图文件存在就直接加载，记忆跨轮次积累
  * 首次运行才创建 3 簇种子骨架（直播簇 / 画图簇 / 框架簇）
  * 刺激词从命令行真实输入，不再写死 demo 词
  * 图文件改名 memory_graph.json，代表真实记忆库

用法：

  python run_v21.py --stimulus 直播              # 喂一个刺激
  python run_v21.py --stimuli "直播 画图 烘焙"   # 喂多个刺激（空格分隔）
  python run_v21.py                              # 不带刺激：只看当前记忆状态
  python run_v21.py --stimulus 烘焙 --no-search  # 跳过搜索眼

"""

import argparse

import os

import subprocess

import sys

import config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))

os.chdir(HERE)

import time
import json

from relay_cognition import RelayCognition
from semantic_eye import SemanticEye, load_corpus_lines

import mood
import talk
import selfsense
import reception

GRAPH = config.GRAPH_FILE

CURIOUS_FILE = config.CURIOUS_FILE

_last_curious = set()

# 缺口计数（三档信号里的状态②）：跨运行累积，撞够次数才写进好奇清单
GAP_LOG = os.path.join(HERE, getattr(config, "GAP_LOG", "gap_log.json"))
GAP_MIN_HITS = getattr(config, "GAP_MIN_HITS", 3)


def seed_first_order(pool, act, n=None):
    """话头顺序：先她**自己认出来的**（响应池），再被联想带起来的（激活）。

    为什么必须这么排（2026-10-18 实测）：激活是饱和的——「吉他」一句点亮 38k 节点、
    能量最高的是 233 的大枢纽（学习/研究/讨论）。纯按能量取前 8，得到的是
    「每日备份已完成 / 嗯...露露想骂 / 想不起来了也没关」这种跟刺激无关的高能量节点，
    8 个话头里 0 个和吉他有关；按响应池（这句话的词她真认得的那一小撮）排，
    「超一流的电吉他手 / 切,你不会吉他 / 你知道泰勒吉他」7/8 相关。
    响应池 = 认字那一层（不饱和），激活 = 联想那一层（会铺开）。先认字，再联想；
    联想只负责补位，不该把认字的挤出去。

    激活那一层只负责补位，按原能量排（试过"能量÷基线"的除权，反而把从没亮过的
    叶子顶上来——见 §54；真正的原因是能量本身算错了，不是排序问题）。
    """
    order = [nid for nid, _ in sorted(pool.items(), key=lambda kv: -kv[1])]
    seen = set(order)
    order += [nid for nid, _ in sorted(act.items(), key=lambda kv: -kv[1])
              if nid not in seen]
    return order[:n] if n else order


def pick_talk_pool(order, nodes, g, n=8, seed_ids=None):
    """挑话头：**经验节点（对话/检索）优先**，不够再用概念表节点补位。

    为什么要有这个：预训练节点 importance=0.3、新建经验节点 0.1，而响应强度含
    importance×0.15 —— 按能量/响应直排的话概念表永远霸榜，实测"注入 4 条经验后
    嘴还是挑不出话"就是这个原因。
    硬约束：**不能把池子清空**（完全没有经验时要能回退），所以补位逻辑必须留着。
    """
    src = set(getattr(config, "GAP_SOURCES", ("对话", "检索")))
    human_tags = set(getattr(config, "TALK_MOUTH_HUMAN_TAGS", ("露露",)))
    # 知识型节点（资料=参考语料、见闻=世界知识）不进"话头"池：
    # 它们是她的记忆，但不是她会拿去说的话。实测见闻挤进池子后话头被带偏——
    # 她答「深海」时说出一句《我的世界》的方块话。
    know = {getattr(config, "SOURCE_RESOURCE", "资料"), getattr(config, "SOURCE_WORLD", "见闻"),
            # 只为"认字"补进来的词（她经历里从没出现过）不参与说话：它们是词表，不是她的话题。
            # 实测 2,145 个这类词把「带概念词」从 3~4 稀释到 1。
            getattr(config, "SOURCE_LEXICON", "词表")}
    seeds = set(seed_ids or ())

    def _class(nid):
        info = g.nodes.get(nid, {}) or {}
        s = info.get("source")
        if s in know:
            return None                      # 知识/词表：不进嘴
        if s in src:
            tg = set(info.get("tags") or [])
            return "heard" if tg & human_tags else "own"
        return "other"

    order = [nid for nid in order if nid in g.nodes and not g.is_echo(nid)]
    picked = []
    # 两层：种子层（这句话她**真认出来**的那些）先占位，激活层只负责补位。
    # 为什么必须分层：只按"她自己说的话优先"分桶，会把主人的 6 个相关种子挤掉——
    # 实测「深海回响」7 个种子里 6 个是主人说的，按老逻辑被 own 桶灌满 8 格，一个没进。
    for want_seed in ((True, False) if seeds else (False,)):
        for cls in ("own", "heard", "other"):
            for nid in order:
                if len(picked) >= n:
                    break
                if (nid in seeds) != want_seed:
                    continue
                if nid in picked:
                    continue
                if _class(nid) != cls:
                    continue
                picked.append(nid)
    # 2026-10-18：她自己说过的话排最前（语料里「露露」是主人、「我」是她）。
    # 「露露」池子的前 8 个话头原本全是主人的话；现在先挑她自己的，再补主人的，最后概念表。
    out = []
    for nid in picked[:n]:
        info = nodes.get(nid, {}) or {}
        out.append((nid, info.get("name") or info.get("title") or nid))
    return out


def note_gap(stimulus, stats):
    """「有词无经验」计数：撞够 GAP_MIN_HITS 次才写进好奇清单。

    为什么不一撞就记：实测图和语料是两个世界——她能说的话题（对话来源占比≈0.98）
    几乎全说得出来，而概念表里那 8260 个预训练概念（占比≈0.00）一次都没被生活碰过。
    一撞就记会一次性灌进几千个概念；**攒够次数**才是"她真想聊却聊不起来"的那几个。
    """
    if (stats or {}).get("state") != "gap":
        return 0
    log = {}
    if os.path.exists(GAP_LOG):
        try:
            with open(GAP_LOG, encoding="utf-8") as f:
                log = json.load(f)
        except Exception:
            log = {}
    log[stimulus] = int(log.get(stimulus, 0)) + 1
    with open(GAP_LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1, sort_keys=True)
    n = log[stimulus]
    print(f"  [缺口] 「{stimulus}」有词无经验（对话占比 {stats['conv_ratio']}、"
          f"池子 {stats['size']}）→ 第 {n} 次撞到")
    if n >= GAP_MIN_HITS:
        add_curious(stimulus)
    return n


def add_curious(word):
    """把一个概念追加进好奇清单（搜索眼 fetch_by_search.py --curious 会读它）。"""
    path = CURIOUS_FILE
    existing = []
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:      # utf-8-sig：别让 BOM 破坏"已存在"判断
            existing = [ln.strip() for ln in f if ln.strip()]
    if word in existing:
        return False
    existing.append(word)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(existing) + "\n")
    print(f"  [好奇] 「{word}」撞够 {GAP_MIN_HITS} 次缺口 → 已记入 {path}"
          f"（下次跑搜索眼 --curious 它自己会去找）")
    return True


def load_or_build_graph():
    """图存在 -> 加载继续积累（并给眼睛拟合 IDF）；不存在 -> 建 3 簇种子骨架（仅首次）"""
    gap = getattr(config, "RELAY_GAP_MODE", "auto")
    gap_pct = getattr(config, "RELAY_GAP_PERCENTILE", 0.98)
    retire_ratio = getattr(config, "RELAY_RETIRE_RATIO", 0.5)

    if os.path.exists(GRAPH):
        g = RelayCognition(GRAPH, relay_gap=gap, relay_gap_percentile=gap_pct,
                           relay_retire_ratio=retire_ratio,
                           min_experience=getattr(config, "GAP_MIN_EXPERIENCE", 3),
                           spread_norm_beta=getattr(config, "SPREAD_NORM_BETA", 0.0),
                           gap_sources=getattr(config, "GAP_SOURCES", ("对话", "检索")))
        if g.relay_gap_info:
            print(f"中继门槛自适应：relay_gap={g.relay_gap} / relay_retire={g.relay_retire}"
                  f"（按 {g.relay_gap_info['edges']} 条边长的 p{gap_pct:.0%} 算出）")
        print(f"加载记忆图: {GRAPH}（{len(g.nodes)} 节点 / {len(g.edges)} 边，继续积累）")
        return _prepare(g)

    print("首次运行：创建初始记忆骨架（3 簇种子）")
    g = RelayCognition(GRAPH, relay_gap=2.5)     # 小图用固定门槛，别让 auto 把门槛算到 0
    z1 = g.add_node("经常在直播间发弹幕", tags=["直播", "弹幕"], source="对话")
    z2 = g.add_node("关注了好多主播", tags=["直播", "主播"], source="对话")
    zc = g.add_node("直播簇", ntype="cluster", tags=["直播"], source="聚类")
    h1 = g.add_node("喜欢画图展示想法", tags=["画图", "绘画"], source="对话")
    h2 = g.add_node("想学点绘画技巧", tags=["画图", "绘画"], source="对话")
    hc = g.add_node("画图簇", ntype="cluster", tags=["画图"], source="聚类")
    f1 = g.add_node("讨论注意力机制", tags=["框架", "注意力"], source="对话")
    f2 = g.add_node("研究语义聚类", tags=["框架", "聚类"], source="对话")
    fc = g.add_node("框架簇", ntype="cluster", tags=["框架"], source="聚类")

    for a, b, ln in [(z1, z2, 0.6), (z1, zc, 0.5), (z2, zc, 0.6),
                     (h1, h2, 0.6), (h1, hc, 0.5), (h2, hc, 0.6),
                     (f1, f2, 0.6), (f1, fc, 0.5), (f2, fc, 0.6)]:
        g.add_edge(a, b, length=ln)
    g.save()
    print(f"初始骨架已落盘: {GRAPH}")
    return _prepare(g)


def _prepare(g):
    """统一装配：眼睛（怎么"看"刺激）+ 嘴（怎么说出来）。两者都按 config 来。"""
    t0 = time.perf_counter()
    attach_eye(g)
    attach_mouth(g)
    g.load_seconds = round(time.perf_counter() - t0, 2)   # 装配耗时（冷启动的真实代价）
    return g


def attach_mouth(g):
    """按 config.TALK_MOUTH 决定要不要给她挂"嘴"（mouth.py 检索式表达层）。

    retrieval = 从她自己的语料里检索原话（不训练、不调模型、不联网）；
    没有语料或检索不出来时，talk.py 会自动退回串节点名。
    """
    if getattr(config, "TALK_MOUTH", "template") != "retrieval":
        print("嘴: template（串激活节点名）")
        return None
    try:
        import mouth as mouth_mod
        m = mouth_mod.RetrievalMouth(g.eye).build(graph=g)   # 句库吃她自己的记忆
        talk.set_mouth(m)
        talk.set_gap_finder(m.speak_gap)      # 缺口话也走检索，模板只兜底
        return m
    except Exception as exc:
        print(f"嘴: 挂载失败（{exc}），退回串节点名")
        return None


def attach_eye(g):
    """按 config.EYE_MODE 给图换眼睛。

    idf   ：用图里的文本拟合一次 IDF。
    graph ：IDF + 词共现图（额外吃 config.EYE_CORPUS_FILES 里的语料）。词图第一次
            建要十几秒，建完缓存到 EYE_TERM_GRAPH，之后启动直接加载——**全程不用
            任何 Transformer / 向量模型**，同义词靠"它们在语料里一起出现过"。
    """
    mode = getattr(config, "EYE_MODE", "char")
    eye = SemanticEye(mode=mode,
                      idf_smooth=getattr(config, "EYE_IDF_SMOOTH", 1.0),
                      walk_hops=getattr(config, "EYE_WALK_HOPS", 2),
                      walk_top=getattr(config, "EYE_WALK_TOP", 12),
                      expand_weight=getattr(config, "EYE_EXPAND_WEIGHT", 0.8),
                      unknown_top=getattr(config, "EYE_UNKNOWN_TOP", 4))
    g.eye = eye
    if mode not in ("idf", "graph"):
        print(f"眼睛: {mode}")
        return eye

    corpus_files = [os.path.join(HERE, p) if not os.path.isabs(p) else p
                    for p in getattr(config, "EYE_CORPUS_FILES", [])]
    sig = _term_graph_signature(g, corpus_files)

    # IDF 也缓存：拟合一次要 3.4s，指纹（节点数 + 语料大小/时间）没变就直接加载
    idf_cache = os.path.join(HERE, getattr(config, "EYE_IDF_CACHE", "eye_idf_cache.json"))
    t0 = time.time()
    loaded_idf = False
    if os.path.exists(idf_cache):
        try:
            with open(idf_cache, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("sig") == sig:
                eye.load_fit(data)
                loaded_idf = True
        except Exception:
            loaded_idf = False
    if not loaded_idf:
        eye.fit([g.node_text(nid) for nid in g.content_nodes()])
        with open(idf_cache, "w", encoding="utf-8") as f:
            json.dump({"sig": sig, **eye.export_fit()}, f, ensure_ascii=False)
    info = eye.info()
    print(f"眼睛: {mode}（jieba={'有' if info['jieba'] else '无'}，"
          f"{info['fitted_docs']} 个节点文本、词表 {info['vocab']} 条，"
          f"{'读缓存' if loaded_idf else '拟合'} {time.time() - t0:.1f}s）")

    if mode == "graph":
        cache = os.path.join(HERE, getattr(config, "EYE_TERM_GRAPH", "term_graph.json"))
        loaded = False
        if os.path.exists(cache):
            try:
                with open(cache, encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("sig") == sig:
                    eye.load_term_graph(cache)
                    loaded = True
                    print(f"词图: 直接用缓存（{len(eye._term_graph)} 词，"
                          f"{sum(len(v) for v in eye._term_graph.values()) // 2} 边）")
            except Exception as exc:
                print(f"词图缓存不可用（{exc}），重建")
        if not loaded:
            t1 = time.time()
            corpus = load_corpus_lines(corpus_files)
            stats = eye.build_term_graph([g.node_text(nid) for nid in g.content_nodes()],
                                         extra_texts=corpus, window=6)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({"sig": sig, "version": 1, "n_docs": stats["docs"],
                           "terms": eye._term_df, "graph": eye._term_graph},
                          f, ensure_ascii=False)
            print(f"词图: 新建完成 {stats}（{len(corpus)} 行语料，{time.time() - t1:.1f}s，"
                  f"已缓存到 {os.path.basename(cache)}）")
    return eye


def _term_graph_signature(g, corpus_files):
    """词图缓存指纹：节点数 + 语料文件的 (大小, 修改时间)。任何一边变了就重建。"""
    sig = {"nodes": len(g.nodes)}
    for p in corpus_files:
        try:
            st = os.stat(p)
            sig[os.path.basename(p)] = [st.st_size, int(st.st_mtime)]
        except OSError:
            sig[os.path.basename(p)] = None
    return sig


def graph_to_mood_view(g):
    """把 RelayCognition 的图翻译成 mood 能读的视图（length -> strength，越短越强）"""
    nodes = {}
    for n in g.nodes.values():
        nodes[n["id"]] = {
            "id": n["id"],
            "name": n["name"],
            "type": n["type"],
            "created_at": n.get("created_at", ""),
            "usage_count": n.get("usage_count", 0),
            "importance": n.get("importance", 0),
        }

    adj = {}
    for e in g.edges.values():
        strength = 1.0 / max(e["length"], 0.05)
        adj.setdefault(e["source_id"], []).append((e["target_id"], strength))
        adj.setdefault(e["target_id"], []).append((e["source_id"], strength))
    return nodes, adj


def run_round(g, stimulus, round_no, do_search):
    global _last_curious
    print(f"\n{'=' * 62}")
    print(f"第 {round_no} 轮  刺激：{stimulus}")
    print('=' * 62)

    g.defer_save = True      # 本轮只在末尾统一存盘（见函数最后），feed 内部不再重复写 30 MiB
    reply, act, log, pool = g.feed(stimulus)
    note_gap(stimulus, getattr(g, "last_pool_stats", None))

    # ---- 自感：眼睛看见刺激，神经被点着（身体体验流）----
    selfsense.record("eye", stimulus)
    if act:
        selfsense.record("nerve", stimulus, f"点着{len(act)}个节点")

    print("  [主链路事件]")
    for ev in g.events[-5:]:
        print("   ·", ev)

    # ---- 情绪读数：种子 = 这轮实际被点火的节点（情绪跟着真实刺激走）----
    nodes, adj = graph_to_mood_view(g)
    if act:
        seeds = sorted(act, key=lambda k: -act[k])[:5]
    else:
        seeds = mood.pick_seeds(nodes, 5)
    m = mood.read_mood(nodes, adj, seeds, threshold=0.25, rounds=6)
    tips = mood.modulate(m)

    # ---- 自感：心跳一下（情绪读数就是她的生理反应）----
    selfsense.record("heart", f"唤醒{m['arousal']:.2f} 好奇{m['curiosity']}",
                     "顺畅" if m["fluency"] >= 0.5 else "卡顿")

    # 好奇心高：只把「相对上次没见过的」新面孔写进好奇清单（增量，不重复搜老概念）
    if m["curiosity"] >= 3:
        fresh_names = [nodes[nid].get("name") or nodes[nid].get("title") or nid
                       for nid in m["fresh_nodes"]]
        fresh_names = [nm for nm in fresh_names if nm not in _last_curious][:3]
        print(f"\n  [情绪] 唤醒 {m['arousal']:.2f} | 顺畅 {m['fluency']:.2f} | 好奇 {m['curiosity']}")
        if not fresh_names:
            print("   -- 好奇的都是老面孔，这轮不重复搜索")
        else:
            _last_curious |= set(fresh_names)
            # 合并写：n ote_gap 攒出来的"缺口概念"不能被这轮的新面孔覆盖掉
            # （原来这里是整文件覆盖，实测把刚记进去的「吉他」直接抹了）
            existing = []
            if os.path.exists(CURIOUS_FILE):
                with open(CURIOUS_FILE, encoding="utf-8-sig") as f:   # 同上，防 BOM
                    existing = [ln.strip() for ln in f if ln.strip()]
            merged = list(dict.fromkeys(existing + [n for n in fresh_names if n not in existing]))
            with open(CURIOUS_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(merged) + "\n")
            print(f"   -- 好奇清单(增量): {'、'.join(fresh_names)}")
            if do_search:
                print("   -- 好奇心驱动：调用搜索眼主动去找 ->")
                r = subprocess.run([sys.executable, "fetch_by_search.py", "--curious", "--per-concept", "2"],
                                   capture_output=True, text=True, encoding="utf-8")
                for ln in r.stdout.splitlines():
                    if ln.strip():
                        print("      " + ln)
                if r.returncode != 0:
                    print("      [搜索眼异常]", r.stderr[-300:])
            else:
                print("   -- （--no-search，跳过搜索）")
    else:
        print(f"\n  [情绪] 唤醒 {m['arousal']:.2f} | 顺畅 {m['fluency']:.2f} | 好奇 {m['curiosity']}（平静，不触发搜索）")

    for t in tips:
        print("   -", t)

    # ---- 话系统：情绪过线 -> 想说话（v0.2：事件记住用了哪些节点，供反应回灌）----
    # 顺序 = 先认字（响应池）再联想（激活），见 seed_first_order 里的实测
    if act or pool:
        talk_pool = pick_talk_pool(seed_first_order(pool, act), nodes, g, seed_ids=set(pool))
    else:
        talk_pool = pick_talk_pool(seeds[:5], nodes, g, n=5)

    # ---- 自省（v0.3）：熟练了就不每轮读自己——只在两种时候才读一下 ----
    # 1) 情绪大波动（唤醒高 / 好奇心爆表）：她有点被顶到，会想"我是谁"
    # 2) 说话池太空（没话可说）：读一下自己，靠身体感找到话头
    want_self = (m["arousal"] >= 0.55 or m["curiosity"] >= 8 or len(talk_pool) < 2)
    if want_self:
        print(f"  [自省] {selfsense.self_read()}")
        talk_pool.append(("__self__", selfsense.self_name()))

    # 缺口话只在她**真的没有经历**时才允许：她明明有经历却说"想不起来了"，
    # 那是假装不会（基线抓到过「露露」几万条经历却答"我没什么经验"）。
    # 有经历、但此刻挑不出合适的句子时，宁可沉默，也不装失忆——沉默由上层如实记。
    _st = (getattr(g, "last_pool_stats", None) or {}).get("state")
    ev_talk = talk.maybe_talk(m, talk_pool, stimulus=stimulus,
                              gap_words=[stimulus] if _st in (None, "gap", "new") else None)
    if ev_talk:
        print(f"  [话] 冲动 {ev_talk['impulse']:.2f}：她开口了「{ev_talk['said']}」"
              f"（已记入 {config.TALK_LOG}）")
        # ---- 自感：嘴开合了一下（她知道自己说过话）----
        selfsense.record("mouth", ev_talk["said"])

    # ---- 自省：说完这句，她拿自己记着的教养规矩核对一遍（标准在她记忆里）----
    try:
        import conscience
        _cat = conscience.review(g, ev_talk["said"], ev_talk.get("used_ids"))
        if _cat:
            print(f"  [自省] 她自己发现这句不合适（{_cat}），已把在意程度降下去")
    except Exception as e:                                # noqa: BLE001
        print(f"  [自省] 跳过（{type(e).__name__}: {e}）")


    # ---- 读：她这一轮被什么刺激到，就顺手读一片相关的事（宽度由 intake 自己调）----
    # 为什么放在这里：读不该是我跑脚本时才发生的事，而是她"活着就在做"的事。
    try:
        import intake
        _w2k = intake.index(g)
        _kids = [x for x in g.nodes.values() if x.get("source") == config.SOURCE_WORLD]
        intake.intake(g, [stimulus], _w2k, len(_kids))
    except Exception as e:                                # noqa: BLE001
        print(f"  [读] 跳过（{type(e).__name__}: {e}）")

    # ---- 用进废退：这一轮她碰到过的词加权、没碰到的衰减（v2.9 起每轮自动跑）----
    # 为什么放在轮末：她这一轮激活了什么、说了什么，就是"今天用过什么"。
    # 之前这一步是手动脚本，词表只进不出；接进轮末后它才是一条持续机制。
    try:
        import useit
        useit.settle(g, touched=[nid for nid, _n in (talk_pool or [])]
                     + ([ev_talk["said"]] if ev_talk else []))
    except Exception as e:                                # noqa: BLE001
        print(f"  [用进废退] 跳过（{type(e).__name__}: {e}）")

    # 情绪日志（复用 mood 的日志格式）
    with open(mood.MOOD_LOG, "a", encoding="utf-8") as f:
        f.write(f"[接入轮{round_no}] arousal={m['arousal']} fluency={m['fluency']} "
                f"curiosity={m['curiosity']} activated={m['activated']}/{m['total']}\n")

    # ---- 自画像：轮末原地刷新（她此刻的节点/边/知识/句库，不新增节点）----
    try:
        import selfportrait
        selfportrait.refresh(g)
    except Exception as e:                                # noqa: BLE001
        print(f"  [自画像] 跳过（{type(e).__name__}: {e}）")

    # ---- 统一落盘（C1，2026-10-18）----
    # 改之前：只在 feed 之后 save 一次，conscience / intake / useit 的改图要等下一轮
    # 才写盘——最后一段刺激的自省节点、读到的唤醒、用进废退的权重全都会丢。
    # 现在一轮只存一次，位置挪到所有器官跑完之后；中途崩了磁盘上仍是上一轮的完整图
    # （save 是 .tmp + os.replace 的原子写），不会写坏。
    g.save()
    return m, ev_talk



def interactive_loop(g):
    """交互模式：主理人直接喂刺激、给反应，亲眼看她的边在变。"""
    print("\n交互模式 —— 你自己来测试她")
    print("  输入刺激喂她（如：直播 / 画图 / 烘焙），回车直接退出")
    print("  她开口后，输入反应：接住 / 冷场（回车=这轮不表态）")
    print("  另外她会**自己**看：你下一条刺激进来时，它落在她上一句的哪儿")
    print("    → 落在她说的点上，那条边自己变短（reception.py，每次 2%，不用你投票）\n")
    round_no = 0
    prev_ev = None
    while True:
        try:
            stim = input("> 刺激: ").strip()
        except EOFError:
            break
        if not stim:
            print("（退出交互）")
            break
        # ---- 接住（自动）：上一句 → 这一句，图自己判断接得紧不紧 ----
        # 放在跑这一轮之前：改动由本轮末尾那次 save 一起落盘，不多写一遍 30 MiB。
        if prev_ev and getattr(config, "RECEPTION_ENABLED", True):
            try:
                rep = reception.reinforce(g, prev_ev, stim, write=True)
                print(f"  [接住] {reception.describe(g, rep)}")
            except Exception as e:                        # noqa: BLE001
                print(f"  [接住] 跳过（{type(e).__name__}: {e}）")
        round_no += 1
        m, ev = run_round(g, stim, round_no, do_search=False)
        prev_ev = dict(ev, _at=time.time()) if ev else None
        if ev:
            try:
                r = input("> 反应 (接住/冷场, 回车跳过): ").strip()
            except EOFError:
                r = ""
            if r in ("接住", "冷场", "+", "-"):
                changed = talk.learn(ev, g, r)
                g.save()
                if changed:
                    print("  [学习·强反馈] 她身体里的边变了：")
                    for a, b, old, new, actn in changed:
                        na = g.nodes.get(a, {}).get("name", a)
                        nb = g.nodes.get(b, {}).get("name", b)
                        if actn == "created":
                            print(f"    {na} --{new}--> {nb}   （新学会的组合）")
                        else:
                            print(f"    {na} --{old}->{new}--> {nb}")
                else:
                    print("  [学习] 这次没有可强化的组合")
                print(f"  图已落盘: {GRAPH}")
            elif r:
                print("  只认 接住 / 冷场，这轮不学习")
        print()

def main():
    ap = argparse.ArgumentParser(description="v2.1 认知系统 · 持续成长模式")
    ap.add_argument("--stimulus", default="", help="喂入一个刺激词/短语，例如 --stimulus 直播")
    ap.add_argument("--stimuli", default="", help="喂入多个刺激，空格分隔，例如 --stimuli \"直播 画图 烘焙\"")
    ap.add_argument("--no-search", action="store_true", help="好奇心触发时不调搜索眼")
    ap.add_argument("--interactive", action="store_true",
                    help="交互模式：你自己喂刺激、给反应（测试话系统用）")
    ap.add_argument("--maintain", action="store_true",
                    help="跑一次维护轮：遗忘/休眠 + 清理 + 长抽象节点（会写盘，自动备份）")
    ap.add_argument("--maintain-dry", action="store_true",
                    help="维护轮只报告不写盘")
    args = ap.parse_args()

    g = load_or_build_graph()

    stims = []
    if args.stimuli.strip():
        stims = args.stimuli.split()
    elif args.stimulus.strip():
        stims = args.stimulus.split()

    if args.interactive:
        interactive_loop(g)
        return

    if not stims:
        if args.maintain or args.maintain_dry:
            run_maintenance(dry=not args.maintain)
            return
        print(f"\n当前记忆图: {GRAPH}")
        print(f"  {len(g.nodes)} 节点 / {len(g.edges)} 边，最近 {min(5, len(g.events))} 条事件:")
        for ev in g.events[-5:]:
            print("   ·", ev)
        print("\n没有喂刺激，本轮未成长。喂法示例：")
        print("  python run_v21.py --stimulus 直播")
        print("  python run_v21.py --stimuli \"直播 画图 烘焙\"")
        return

    print(f"\nv2.1 认知系统 · 持续成长（共 {len(stims)} 个刺激）")
    for i, stim in enumerate(stims, 1):
        run_round(g, stim, i, do_search=not args.no_search)

    if args.maintain or args.maintain_dry:
        run_maintenance(dry=not args.maintain)

    print("\n" + "=" * 62)
    print(f"本轮成长完成。记忆图: {GRAPH}（现 {len(g.nodes)} 节点 / {len(g.edges)} 边）  情绪日志: {mood.MOOD_LOG}")
    print("=" * 62)


def run_maintenance(dry=False, rounds=1):
    """跑一次维护轮（遗忘 / 清理 / 抽象）。dry=False 时写盘，maintenance 会先自动备份。"""
    import maintenance
    rep = maintenance.maintain(apply=not dry, rounds=rounds)
    maintenance.print_report(rep)
    return rep


if __name__ == "__main__":
    main()
