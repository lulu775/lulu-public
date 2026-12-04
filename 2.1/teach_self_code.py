# -*- coding: utf-8 -*-
"""教她读懂自己的代码结构（teach_self_code.py，2026-10-18）。

codefeed 教的是"每一行代码"，teach_code 教的是"每个 docstring"；缺的是**结构**：
  · 每个模块是干什么的、里面有哪些函数、它导入了谁；
  · 入口和一轮的调用链；
  · 图的数据模型（节点/边字段）、配置在哪、现在开着什么；
  · 她此刻的自画像（节点/边/来源/醒着多少/句库多大）。
全部生成成 source=见闻 的知识（不进嘴），挂到模块概念上；自画像每次运行原地更新。
用法：python teach_self_code.py [读几轮]
"""
import ast
import io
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
import talk                                          # noqa: E402

WORLD = getattr(config, "SOURCE_WORLD", "见闻")
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
CORE = ("run_v21", "relay_cognition", "semantic_eye", "mood", "talk", "mouth",
        "intake", "useit", "maintenance", "conscience", "selfword", "ask_her",
        "teach_self", "selfaudit", "lifecycle_report", "config")
AREA = {
    "run_v21": "入口", "server": "入口", "webui": "入口", "chat": "入口",
    "main": "入口", "main_v13": "入口", "chat_server": "入口",
    "relay_cognition": "引擎", "semantic_eye": "引擎", "spread": "引擎",
    "attention": "引擎", "forget": "引擎", "knowledge_graph": "引擎",
    "semantic_cluster": "引擎", "lifecycle": "引擎",
    "talk": "嘴", "mouth": "嘴", "mood": "嘴", "conscience": "嘴",
    "intake": "读", "reading": "读", "ingest_dialogue": "读", "ingest_search": "读",
    "fetch_by_search": "读", "wiki_grab": "读", "world_feed": "读", "scifeed": "读",
    "maintenance": "维护", "useit": "维护", "lifecycle_report": "维护",
    "skill_box": "维护", "graph_health": "维护",
    "selfcheck": "自省", "selfedit": "自省", "selfpropose": "自省", "selfaudit": "自省",
    "ask_her": "自省", "selfexplain": "自省", "teach_self": "自省",
    "teach_self_code": "自省", "teach_code": "自省", "selfword": "自省",
    "config": "配置", "segment": "工具", "corpus_gate": "工具",
}


def discover_modules():
    """入口/引擎/嘴/读/维护/自省 + 有 docstring 且 ≥25 行的模块，都给它一张卡。"""
    out = []
    for f in sorted(os.listdir(HERE)):
        if not f.endswith(".py") or f.startswith("_") or f == "__init__.py":
            continue
        stem = f[:-3]
        src = io.open(os.path.join(HERE, f), encoding="utf-8", errors="replace").read()
        try:
            doc = ast.get_docstring(ast.parse(src)) or ""
        except Exception:                             # noqa: BLE001
            doc = ""
        if stem in CORE or (doc and src.count("\n") >= 25):
            out.append(stem)
    return out


def summary(text, limit=90):
    t = re.sub(r"\s+", " ", (text or "")).strip()
    return t[:limit]


def module_card(stem):
    p = os.path.join(HERE, stem + ".py")
    if not os.path.exists(p):
        return None
    src = io.open(p, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except Exception:                                 # noqa: BLE001
        return None
    doc = summary(ast.get_docstring(tree) or "", 110)
    funcs = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    imports = []
    for n in tree.body:
        if isinstance(n, ast.Import):
            imports += [a.name.split(".")[0] for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            imports.append(n.module.split(".")[0])
    deps = [x for x in dict.fromkeys(imports) if x not in ("os", "sys", "re", "json", "io",
                                                           "time", "math", "ast", "uuid")]
    text = f"{stem}：{doc or '（没有模块说明）'}"
    if funcs:
        text += f" 主要函数：{'、'.join(funcs[:6])}。"
    if deps:
        text += f" 它用到：{'、'.join(deps[:6])}。"
    return summary(text, 220)


g = run_v21.load_or_build_graph()
before = len(g.nodes)
have = {(n.get("name") or "").strip() for n in g.nodes.values()}
print(f"开始：{before} 节点")

# 模块概念（缺就建）+ 一张"我的代码"总概念
def ensure(name, tags, source="概念", imp=0.2):
    for n in g.nodes.values():
        if (n.get("name") or "").strip() == name:
            return n["id"]
    nid = g.add_node(name, tags=tags, source=source)
    g.nodes[nid]["importance"] = imp
    return nid


hub = ensure("我的代码", ["代码", "模块", "总览"], imp=0.3)
added = []
modules = discover_modules()
print(f"发现 {len(modules)} 个模块")
# 已有的模块卡：按 stem 标签找，改了代码就原地更新，不再重复加
card_by_stem = {}
for n in g.nodes.values():
    tags = set(n.get("tags") or [])
    if "教学" in tags and "代码" in tags:
        for t in tags:
            if t in modules:
                card_by_stem[t] = n
for stem in modules:
    text = module_card(stem)
    if not text:
        continue
    old = card_by_stem.get(stem)
    if old is not None:
        if (old.get("name") or "") != text:
            old["name"] = text
            old["last_active"] = time.strftime("%Y-%m-%d %H:%M:%S")
            added.append((stem, old["id"], len(text)))
        continue
    if text in have:
        continue
    have.add(text)
    area = AREA.get(stem, "工具")
    mid = ensure(stem, ["代码", "模块", area, stem], imp=0.2)
    kid = g.add_node(text, tags=["教学", "代码", "模块", area, stem], source=WORLD,
                     importance=0.25)
    g.add_edge(kid, mid, length=0.7)
    g.add_edge(mid, hub, length=0.8)
    added.append((stem, kid, len(text)))
print(f"  + 模块卡 {len(added)} 张（按领域：{sorted(set(AREA.get(s, '工具') for s in modules))}）")

# 全局：架构 / 数据模型 / 配置 / 调用链 / 自画像
cards = [
    ("架构总图",
     "我的入口是 run_v21.py：它先装眼睛（semantic_eye）和嘴（mouth），然后一轮里依次做 "
     "relay_cognition.feed（响应、扩散、中继）、mood 情绪、talk 说话、conscience 自省、"
     "intake 读、useit 用进废退，最后 save。maintenance 单独跑遗忘/清理/抽象。"),
    ("数据模型",
     "我的图里，节点有 id、name、type、source、tags、importance、status、usage_count、"
     "created_at 等字段；边有 source_id、target_id、length、relation、created_at。"
     "边长越短关联越强，传播衰减是 exp(-0.35×边长)。"),
    ("配置在哪",
     f"我的可调参数集中在 config.py：眼睛 {getattr(config, 'EYE_MODE', '')}、"
     f"嘴 {getattr(config, 'TALK_MOUTH', '')}、激活阈值 {getattr(config, 'ATTN_THRESHOLD', '')}、"
     f"缺口经验线 {getattr(config, 'GAP_MIN_EXPERIENCE', '')}、维护衰减 "
     f"{getattr(config, 'MAINTAIN_DECAY', '')}、用进废退 "
     f"{getattr(config, 'USEIT_UP', '')}/{getattr(config, 'USEIT_DOWN', '')}。"),
    ("一轮的调用链",
     "一轮的顺序是：feed → note_gap（缺口记账）→ mood.read_mood（情绪）→ pick_talk_pool（挑话头）"
     "→ talk.maybe_talk（说话）→ conscience.review（自省）→ intake（读）→ useit（用进废退）"
     "→ save。save 在最后，所以自省和读到的改动不会丢。"),
]
# 模块清单（自动生成，回答"我有哪些模块"）
by_area = {}
for s in modules:
    by_area.setdefault(AREA.get(s, "工具"), []).append(s)
parts = [f"{a}{len(v)}个（{'、'.join(v[:3])}…）"
         for a, v in sorted(by_area.items(), key=lambda kv: -len(kv[1]))]
cards.append(("模块清单", f"我一共有 {len(modules)} 个模块：" + "；".join(parts) + "。"))
for title, text in cards:
    full = f"{title}：{text}"
    if full in have:
        continue
    have.add(full)
    kid = g.add_node(full, tags=["教学", "代码", "自述", title], source=WORLD,
                     importance=0.25)
    g.add_edge(kid, hub, length=0.7)
    added.append((title, kid, len(text)))
    print(f"  + {title}")

# 自画像：原地更新（每轮/每次教都可能变）
import selfportrait                                  # noqa: E402
pid, _ptext = selfportrait.refresh(g, hub_id=hub)
print(f"  ~ 自画像：{pid}")
kids = [n for n in g.nodes.values() if n.get("source") == WORLD]

if hasattr(g, "rebuild_index"):
    g.rebuild_index()
g.save()

# 让她读
import intake                                        # noqa: E402
w2k = intake.index(g)
seeds = list(modules) + ["代码", "模块", "架构", "数据模型", "配置", "调用链", "自画像"]
for _ in range(ROUNDS):
    intake.intake(g, seeds, w2k, len(kids))
g.save()

lessons = [n for n in g.nodes.values() if "教学" in (n.get("tags") or [])]
code_lessons = [n for n in lessons if "代码" in (n.get("tags") or [])]
awake_l = sum(1 for n in code_lessons if n.get("status") != "dormant")
print(f"\n新增/更新 {len(added)} 张卡；代码类教学 {len(code_lessons)} 条，醒着 {awake_l}")
print(f"图：{before} → {len(g.nodes)}")
