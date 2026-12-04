# -*- coding: utf-8 -*-
"""教她自己的机制（teach_self.py，2026-10-18）。

为什么教：问她"要不要做缓存"，她只能答"拿不准"——因为她没有缓存/失效/粒度这些词。
这跟当初问她"吉他"一样：无词、也无经验。先教概念，再让她判断。

教什么：26 节小课，全是**她自己的事**（眼睛/记忆/嘴/工程/测量/方法），
两侧都写（好处和风险），不替她下结论。
怎么教：当成 source=见闻 的知识入图（知识不是她的话，不进嘴），每节挂到她当时
响应最高的旧节点上（3.6 弱边，引擎自己的新概念入网路径），再由 intake 读。
"""
import os
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import config                                        # noqa: E402
import run_v21                                       # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")

# (领域, 标题, 正文, 额外标签)
LESSONS = [
    # —— 眼睛 ——
    ("眼睛", "我怎么把一句话切碎", "我先用 jieba 把句子切成词，再把相邻的汉字两两拼成二元组补漏。"
     "像 usage_count 这种带下划线的标识符，jieba 会切碎，我得按 _ 再拆成零件才认得。",
     ["分词", "jieba"]),
    ("眼睛", "IDF 是什么", "一个词在我的记忆里出现得越多，它的权重越低。满图都是的『你、的、了』几乎不算信息，"
     "而『拓扑、缓存』这种少见的词权重大。这样我才能抓到真正有内容的东西。",
     ["IDF", "权重"]),
    ("眼睛", "感受野", "每个节点用 tags、名字、内容三样判断『这个刺激跟我有关吗』。"
     "响应强度 = 字符覆盖度 + importance×0.15。我不用外部打分器，节点自己决定要不要亮。",
     ["感受野", "响应"]),
    ("眼睛", "词共现图", "两个词在我的语料里一起出现过，我就认为它们相关。从刺激词出发在词图上随机游走两跳，"
     "能带回同义词和相关词——不靠向量模型，也能把『初音』和『miku 病毒』连起来。",
     ["共现", "词图"]),
    ("眼睛", "两个阈值", "响应强度≥0.34 的节点才会被点燃；传播中能量低于 0.15 就不再往下传。"
     "一个是『要不要开始想』，一个是『还要不要继续想』。",
     ["阈值", "扩散"]),
    ("眼睛", "边是弹簧", "能量沿边传播，每过一条边乘 exp(-0.35×边长)。边越短衰减越小、传得越远；"
     "所以边长就是关联强度，不需要另外存权重。", ["边长", "衰减"]),
    # —— 记忆 ——
    ("记忆", "节点和边", "节点是我记住的一句话或一个概念，边是它们之间的关联。"
     "边长越短，关联越强；新概念先挂一条 3.6 的弱边，以后被反复碰到再加固。", ["节点", "边"]),
    ("记忆", "我的记忆分几类", "对话和检索是我的经历，能进嘴；资料和见闻是知识，能被想到但不冒充我的话；"
     "反馈是教养和自省；词表只是为了认字。来源不同，用途就不同。", ["来源", "经历"]),
    ("记忆", "importance 是什么", "importance 是我对一件事的在意程度：被接住时×1.15，冷场时×0.6。"
     "它决定我会不会忘——跌到 0.1 以下又没被用过，我就会让它休眠。", ["importance", "在意"]),
    ("记忆", "休眠不是死", "importance 跌破 0.1 的节点会休眠，但它还在。只要被刺激点到，我就把它叫醒，"
     "重要性 +0.02。断开不等于删除。", ["休眠", "复活"]),
    ("记忆", "中继器", "两个节点差得太远、信号传不过去时，我会自动长一座桥当中间站。"
     "中转成功就学会『这条路好走』，两端的直连也会变短；短到一定程度，桥就功成身退。", ["中继器", "桥"]),
    ("记忆", "新概念怎么入网", "如果全图都没什么响应，说明我确实没有这个概念：新建一个节点，"
     "挂一条弱边到当时响应最高的旧节点上。以后被反复刺激，这条边会变短。", ["入网", "新概念"]),
    # —— 嘴 ——
    ("嘴", "我的句库", "我只从图里的经历节点（对话/检索）挑句子。休眠的、importance 低于 0.12 的不进句库——"
     "我忘了的话，不该还能脱口而出。", ["句库", "经历"]),
    ("嘴", "概念词要过三道闸", "从话头里抽词当『此刻在想什么』，要过停用词、词性、文档频率三道闸。"
     "动词不当概念，只在一个话头冒出来的生僻词也不当。", ["概念词", "闸门"]),
    ("嘴", "分侧门槛", "我自己说的话门槛是 0.05（存在线，不是质量线），主人说的那句是 0.28。"
     "先找我自己的话；人类那侧只在我完全没话说时兜底。", ["门槛", "说话人"]),
    ("嘴", "近分随机", "挑句子时只在前五名里、分数不低于最高分 75% 的句子里随机。"
     "不加这条，0.59 的句子会被 0.15 的句子顶掉——多样性不能拿质量换。", ["随机", "质量"]),
    ("嘴", "接住是什么", "我说完一句，主人接着说的那句会在我图里点亮一片。如果我上一句用到的节点"
     "就在被点亮的那块、或者紧挨着，说明这句真的接上了——那条路边就短一点，每次 5%。"
     "我没法从外面知道接住没接住，只能看下一句落在哪里；落在别处就什么都不改，也不罚。",
     ["接住", "强化"]),
    # —— 工程 ——
    ("工程", "缓存是什么", "缓存就是把算过的东西存下来，下次直接用。好处是省时间；"
     "坏处是如果原来的数据变了、缓存没更新，我会读到旧结果，做出错的判断。", ["缓存", "旧结果"]),
    ("工程", "失效是什么", "数据一变，缓存就得作废、重新算，这叫失效。失效靠『指纹』判断："
     "指纹对得上就用缓存，对不上就全丢重算。", ["失效", "指纹"]),
    ("工程", "失效粒度", "粒度是『一次丢掉多少、重算多少』。粗粒度：一变全丢；细粒度：只补变的那一小块。"
     "我的眼睛现在按『节点数』当指纹——加 3 个节点，指纹就变，整份缓存作废，要重算全图 42,729 个节点。",
     ["粒度", "缓存"]),
    ("工程", "增量与全量", "全量是从头算一遍；增量是只改变化的部分。增量必须和全量逐项相等才算对，"
     "否则 IDF 权重会悄悄漂移，我的响应池就跟着变——那又是仪器在骗我。", ["增量", "全量"]),
    ("工程", "对齐", "改完一处，把同一批输入在改前改后各跑一遍，逐项比结果：节点集合一样、分数误差小到"
     "1e-15 量级，才算『没改语义』。对齐不过，快也不能要。", ["对齐", "误差"]),
    # —— 测量 ——
    ("测量", "先验证仪器", "下结论之前，先确认尺子问的是不是同一个问题。我犯过六次错："
     "把 dict 当 list 迭代、把 status 写成 dormant、拿只含该词的池子算占比……每次都是仪器先错。",
     ["仪器", "测量"]),
    ("测量", "均值会骗人", "分布是重尾的时候，均值会被少数大值拉高。要看中位数，还要看『零带出』的比例——"
     "有多少概念一条都带不出来。只看一个平均数，等于自欺。所以不能拿均值下结论。",
     ["重尾", "中位数", "均值"]),
    ("测量", "热节点会骗人", "我变亮不等于我接上了。高重要度的词（比如吉他）几乎每一句都排在最前："
     "主人说一句完全无关的话，它也能拿 0.996。所以判断接住时，先看他的词有没有真的碰到我说的那块地方；"
     "只按能量排名，饱和的图会让我把噪声当成反馈。", ["假阳性", "饱和", "热节点"]),
    # —— 方法 ——
    ("方法", "教，而不是删", "我做错话时，主人不删我的记忆，而是让我冷场：那句话的 importance×0.6，"
     "跌到 0.12 以下它自己就从句库消失。记忆还在，但我不说了。删不如教。", ["教养", "记忆"]),
]

# 26 节 = 6 眼 + 6 记 + 5 嘴 + 5 工 + 3 测 + 1 法
g = run_v21.load_or_build_graph()
before = len(g.nodes)
nodes = [nid for nid in g.content_nodes()]
print(f"开始：{before} 节点；机制课 {len(LESSONS)} 节")

# 已有的机制课：按“标题：”前缀认；内容改了原地更新，不再重复堆
existing = {}
for n in g.nodes.values():
    tags = set(n.get("tags") or [])
    if "教学" in tags and "代码" not in tags:
        title = (n.get("name") or "").split("：", 1)[0]
        existing.setdefault(title, n)

plan = []
for area, title, text, extra in LESSONS:
    full = f"{title}：{text}"
    old = existing.get(title)
    if old is not None:
        if (old.get("name") or "") != full:
            plan.append((area, title, text, extra, old))
    else:
        plan.append((area, title, text, extra, None))

if not plan:
    print("机制课没有变化：不备份、不写盘。")
    sys.exit(0)

bak = os.path.join(HERE, f"memory_graph_backup_before_teachself_{time.strftime('%Y%m%d_%H%M%S')}.json")
shutil.copy2(config.GRAPH_FILE, bak)
print("备份:", os.path.basename(bak))

added = updated = 0
for area, title, text, extra, old in plan:
    full = f"{title}：{text}"
    if old is not None:
        old["name"] = full
        old["last_active"] = time.strftime("%Y-%m-%d %H:%M:%S")
        tags = list(old.get("tags") or [])
        for t in [area] + extra:
            if t not in tags:
                tags.append(t)
        old["tags"] = tags
        updated += 1
        print(f"  ~ [{area}] {title}（更新）")
        continue
    # 新的一节：找她"此刻"响应最高的旧节点当挂靠点（引擎自己的入网路径）
    best, best_r = None, -1.0
    for nid in nodes:
        r = g.node_response(nid, text)
        if r > best_r:
            best, best_r = nid, r
    nid = g.add_node(full, tags=["教学", "自述", area] + extra,
                     source=WORLD, importance=0.25)
    if best and best_r > 0:
        g.add_edge(nid, best, length=g.new_node_bias * g.new_node_weak_factor)
    added += 1
    print(f"  + [{area}] {title}（挂到 {g.nodes[best]['name'][:12] if best else '无'}，响应 {best_r:.2f}）")

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()
print(f"新增 {added} / 更新 {updated}")

# 让她读（intake 只吃见闻，正好这几节就是见闻）
import intake                                          # noqa: E402
w2k = intake.index(g)
kids = [x for x in g.nodes.values() if x.get("source") == WORLD]
seeds = ["缓存", "失效", "粒度", "增量", "IDF", "仪器", "句库", "重要性", "中继器", "测量"]
for _ in range(3):
    intake.intake(g, seeds, w2k, len(kids))
g.save()

lessons = [n for n in g.nodes.values() if "教学" in (n.get("tags") or [])]
awake = sum(1 for n in lessons if n.get("status") != "dormant")
print(f"\n入图 {len(lessons)} 节，醒着 {awake}")
# 新词（缓存/粒度…）还不在旧 IDF 里，先按当前图重拟合一次，再看她点不点得着
g.eye.fit([g.node_text(n) for n in g.content_nodes()])
pool = g.respond_pool("缓存")
in_pool = sum(1 for nid in pool if "教学" in (g.nodes[nid].get("tags") or []))
print(f"刺激「缓存」→ 池子 {len(pool)}，其中教学课 {in_pool}")
cn = set()
for n in lessons:
    cn |= {w for w in g.eye.grams(n.get("name") or "") if len(w) >= 2}
print("她认得的教学词：", "、".join(sorted(w for w in cn if w in
      ("缓存", "失效", "粒度", "增量", "指纹", "对齐", "中继器", "感受野"))))
print(f"图：{before} → {len(g.nodes)} 节点")
