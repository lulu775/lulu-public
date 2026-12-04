# -*- coding: utf-8 -*-
"""
v2.1 维护轮（maintenance）—— 让"遗忘 / 休眠 / 清理 / 抽象"在活图上真的发生
==========================================================================
背景：机制一直只活在演示图和 growth_system 里。活图（memory_graph.json）从来
没有人给它跑过遗忘——因为 run_v21 / server / webui 都没有 import forget / lifecycle，
于是 14345 个节点 100% 是 active，中继器和遗忘等于一直在待机。

这个模块就是补上那个"维护轮"：一次调用做四件事，每件都先报告、后动手。

  1) decay   ：没被用过的节点按轮次衰减重要性；跌破下限且从未被用过 → 转 dormant
  2) prune   ：清孤点（没有任何边）、夹住零长边、合并重复边、回收无效中继器
  3) clusters：按分词共现给 leaf 聚类，长出 cluster 抽象节点（"从对话里长出概念"）
  4) report  ：报告每一项"看了多少、动了多少"，可直接存 json

安全阀：
  * 默认 dry-run，只报告不写盘；要真写盘必须显式 --apply
  * --apply 之前自动备份成 memory_graph_backup_before_maint_<时间>.json（沿用项目惯例）
  * 一次维护最多让 40% 的节点休眠（可调），超了本轮就不休眠，只衰减

用法：
  python maintenance.py                     # dry-run：只看看会发生什么
  python maintenance.py --apply             # 真跑一轮（先备份）
  python maintenance.py --apply --rounds 3  # 连续跑 3 轮衰减（看遗忘曲线）
  python maintenance.py --only prune        # 只做某一项
  python maintenance.py --report maint.json # 报告存 json
"""

import argparse
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                        # noqa: E402
from relay_cognition import RelayCognition           # noqa: E402
from semantic_eye import default_tokenize            # noqa: E402


def _cfg(name, default):
    return getattr(config, name, default)


def _now_stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _rotate_backups(graph_path, keep, prefix="memory_graph_backup_before_maint_"):
    """只留最近 keep 份**维护轮**备份（C2，2026-10-18）。

    为什么：每跑一次 --apply 就复制一份 30 MB，已积 20 份 / 约 405 MB。
    只轮转这一种前缀——ingest / purge / fix 等脚本的备份用途不同，不碰。
    排序按修改时间，保留最新的 keep 份；返回被删掉的文件名（报告里留痕）。
    """
    if not keep or keep <= 0:
        return []
    d = os.path.dirname(os.path.abspath(graph_path))
    try:
        files = [os.path.join(d, f) for f in os.listdir(d)
                 if f.startswith(prefix) and f.endswith(".json")]
    except OSError:
        return []
    # 只信 d 里的文件：逐个确认 resolved 父目录就是 d（防止意外删除别处文件）
    files = [f for f in files if os.path.dirname(os.path.abspath(f)) == d]
    if len(files) <= keep:
        return []
    files.sort(key=lambda p: os.path.basename(p), reverse=True)   # 文件名里就是时间戳
    removed = []
    for p in files[keep:]:
        try:
            os.remove(p)
            removed.append(os.path.basename(p))
        except OSError:
            pass
    return removed


# ==================== 1) 遗忘：衰减 + 休眠 ====================
def decay(g, rate=None, floor=None, max_dormant_fraction=None, rounds=1, dry=True):
    """没被用过的节点重要性 ×rate；跌破 floor 且 usage_count==0 → status='dormant'。

    注意：预训练节点也参与（它们的 importance 0.3，每轮 ×0.9，约 12 轮后跌破 0.1），
    这是设计里就写明的"预训练边不被走到会衰退"。被激活会 importance +0.02 并 usage_count+1，
    所以复习能救回来——不是单向删除。
    """
    rate = _cfg("MAINTAIN_DECAY", 0.9) if rate is None else rate
    floor = _cfg("MAINTAIN_DORMANT_FLOOR", 0.1) if floor is None else floor
    max_frac = (_cfg("MAINTAIN_MAX_DORMANT_FRACTION", 0.4)
                if max_dormant_fraction is None else max_dormant_fraction)

    rep = {"rounds": rounds, "decayed": 0, "would_dormant": 0, "went_dormant": 0,
           "dormant_cap_hit": False, "active_before": 0}
    content = [n for n in g.nodes.values() if not g.is_relay(n["id"])]
    rep["active_before"] = sum(1 for n in content if n.get("status") == "active")

    for _ in range(max(1, rounds)):
        for n in content:
            if n.get("status") != "active":
                continue
            if n.get("usage_count", 0) > 0:      # 用过的不衰减（复习即保命）
                continue
            imp = float(n.get("importance", 0.1))
            if imp <= 0:
                continue
            new_imp = round(imp * rate, 4)
            if new_imp != imp:
                rep["decayed"] += 1
                if not dry:
                    n["importance"] = new_imp
            if new_imp < floor:
                rep["would_dormant"] += 1

    # 休眠名单（受安全阀限制）
    cand = [n for n in content
            if n.get("status") == "active" and n.get("usage_count", 0) == 0
            and float(n.get("importance", 0.1)) < floor]
    cap = int(len(content) * max_frac)
    if len(cand) > cap:
        rep["dormant_cap_hit"] = True
        cand = cand[:cap]
    rep["went_dormant"] = len(cand)
    if not dry:
        for n in cand:
            n["status"] = "dormant"
            n["dormant_since"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return rep


# ==================== 2) 清理 ====================
def prune(g, min_edge_length=None, dry=True):
    """孤点 / 零长边 / 重复边 / 无效中继器。"""
    min_len = _cfg("MAINTAIN_MIN_EDGE_LENGTH", 0.15) if min_edge_length is None else min_edge_length
    rep = {"orphans_removed": [], "zero_len_clamped": 0, "dup_edges_removed": 0,
           "relays_retired": []}

    # --- 孤点：没有任何边的内容节点（连不上任何记忆，永远只能被直接点名）---
    touched = set()
    for e in g.edges.values():
        touched.add(e["source_id"])
        touched.add(e["target_id"])
    orphans = [n for n in g.nodes.values()
               if n["id"] not in touched and not g.is_relay(n["id"])]
    rep["orphans_removed"] = [n["name"] for n in orphans]
    if not dry:
        for n in orphans:
            g.delete_node(n["id"])          # 走引擎的删除，连带维护邻接索引

    # --- 零长边：length=0 表示零衰减传播，等于一条"超级高速路"，夹到最小长度 ---
    for e in g.edges.values():
        if isinstance(e.get("length"), (int, float)) and e["length"] < min_len:
            rep["zero_len_clamped"] += 1
            if not dry:
                e["length"] = min_len

    # --- 重复边：同一对节点之间多于一条，只留最短的那条 ---
    seen = {}
    for eid, e in list(g.edges.items()):
        if e["source_id"] == e["target_id"]:
            if not dry:
                g.remove_edge(eid)
            rep["dup_edges_removed"] += 1
            continue
        key = tuple(sorted((e["source_id"], e["target_id"])))
        old = seen.get(key)
        if old is None:
            seen[key] = (eid, e["length"])
            continue
        rep["dup_edges_removed"] += 1
        if not dry:
            if e["length"] < old[1]:
                g.remove_edge(old[0])
                seen[key] = (eid, e["length"])
            else:
                g.remove_edge(eid)

    # --- 无效中继器：两端已直连且直连够短（路已通），或从未被借道 ---
    for n in list(g.nodes.values()):
        if not g.is_relay(n["id"]):
            continue
        eps = n.get("endpoints") or []
        hits = n.get("relay_hits", 0)
        if len(eps) == 2:
            direct = g.get_edge(eps[0], eps[1])
            if direct is not None and direct["length"] <= g.relay_retire:
                reason = f"两端已直连（{direct['length']} ≤ retire {g.relay_retire}）"
                rep["relays_retired"].append(f"{n['name']}（{reason}）")
                if not dry:
                    g._retire_relay(n["id"], reason)
                continue
        if hits == 0 and not n.get("last_borrowed"):
            rep["relays_retired"].append(f"{n['name']}（从未被借道）")
            if not dry:
                g._retire_relay(n["id"], "从未被借道")
    return rep


# ==================== 3) 抽象：聚类长 cluster 节点 ====================
def grow_clusters(g, min_size=None, max_df=None, max_clusters=None,
                  max_members=None, dry=True):
    """按分词共现给 leaf 聚类，长出 cluster 抽象节点。

    选词规则（v2.1 调过一轮，第一版把"什么/工具"这种也聚成簇，全是噪声）：
      * 出现在 [min_size, max_df] 个节点里的 token 才算候选（太常见没信息量、太罕见不成簇）
      * 停用词表直接排除（什么/怎么/我们/可以…这些是句子零件，不是概念）
      * token 至少要含一个汉字
      * 已经被别的簇收编过的节点不再重复收
    成员排序：预训练概念节点优先（它们本来就是概念），然后是名字短的
      —— 这样"吉他簇"收的是"吉他评测办公室"，而不是一句长长的对话。
    """
    min_size = _cfg("MAINTAIN_CLUSTER_MIN_SIZE", 8) if min_size is None else min_size
    max_df = _cfg("MAINTAIN_CLUSTER_MAX_DF", 400) if max_df is None else max_df
    max_clusters = _cfg("MAINTAIN_CLUSTER_MAX_PER_PASS", 20) if max_clusters is None else max_clusters
    max_members = _cfg("MAINTAIN_CLUSTER_MAX_MEMBERS", 60) if max_members is None else max_members
    stops = {w.strip() for w in _cfg("MAINTAIN_CLUSTER_STOPWORDS", "").split(",") if w.strip()}

    rep = {"created": [], "candidates": 0, "skipped_existing": 0, "skipped_stopword": 0}

    existing_cluster_names = {n["name"] for n in g.nodes.values() if n.get("type") == "cluster"}
    # 已被簇收编的成员
    member_of = set()
    cluster_ids = {n["id"] for n in g.nodes.values() if n.get("type") == "cluster"}
    for e in g.edges.values():
        if e["source_id"] in cluster_ids:
            member_of.add(e["target_id"])
        elif e["target_id"] in cluster_ids:
            member_of.add(e["source_id"])

    tok2nodes = defaultdict(list)
    for n in g.nodes.values():
        if n.get("type") != "leaf" or n["id"] in member_of:
            continue
        text = "".join(n.get("tags", [])) + n.get("name", "")
        for tok in set(default_tokenize(text)):
            tok = tok.strip()
            if len(tok) < 2:                                  # 单字不成簇
                continue
            if not any("\u4e00" <= c <= "\u9fff" for c in tok):   # 至少含一个汉字
                continue
            if tok in stops:
                rep["skipped_stopword"] += 1
                continue
            tok2nodes[tok].append(n)

    groups = [(tok, ns) for tok, ns in tok2nodes.items() if min_size <= len(ns) <= max_df]
    groups.sort(key=lambda kv: (-len(kv[1]), kv[0]))     # 大簇优先，确定性排序
    rep["candidates"] = len(groups)

    def concept_rank(n):
        """越小越像概念：预训练节点优先，然后名字短的优先。"""
        return (0 if n.get("source") == "pretrained" else 1, len(n.get("name", "")), n.get("name", ""))

    for tok, ns in groups:
        if len(rep["created"]) >= max_clusters:
            break
        name = f"{tok}簇"
        if name in existing_cluster_names:
            rep["skipped_existing"] += 1
            continue
        members = sorted(ns, key=concept_rank)[:max_members]
        if len(members) < min_size:
            continue
        entry = {"name": name, "token": tok, "members": len(members),
                 "sample": [m["name"][:24] for m in members[:3]]}
        rep["created"].append(entry)
        if not dry:
            cid = g.add_node(name, tags=[tok], ntype="cluster", source="聚类")
            for m in members:
                g.add_edge(cid, m["id"], length=0.55)
            existing_cluster_names.add(name)
    return rep


# ==================== 主流程 ====================
def maintain(graph_path=None, apply=False, rounds=1, only=None, report_path=None):
    graph_path = graph_path or os.path.join(HERE, _cfg("GRAPH_FILE", "memory_graph.json"))
    t0 = time.time()
    g = RelayCognition(graph_path, relay_gap=_cfg("RELAY_GAP_MODE", "auto"),
                       relay_gap_percentile=_cfg("RELAY_GAP_PERCENTILE", 0.98),
                       relay_retire_ratio=_cfg("RELAY_RETIRE_RATIO", 0.5))
    before = {"nodes": len(g.nodes), "edges": len(g.edges),
              "dormant": sum(1 for n in g.nodes.values() if n.get("status") == "dormant")}

    report = {"graph": graph_path, "mode": "apply" if apply else "dry-run",
              "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "before": before, "relay_gap": {"value": g.relay_gap,
                                              "retire": g.relay_retire,
                                              "info": g.relay_gap_info}}

    if only in (None, "decay"):
        report["decay"] = decay(g, rounds=rounds, dry=not apply)
    if only in (None, "prune"):
        report["prune"] = prune(g, dry=not apply)
    if only in (None, "clusters"):
        report["clusters"] = grow_clusters(g, dry=not apply)

    backup = None
    if apply:
        backup = os.path.join(os.path.dirname(graph_path),
                              f"memory_graph_backup_before_maint_{_now_stamp()}.json")
        shutil.copy2(graph_path, backup)
        # C2：备份轮转（保留最近 N 份；0 = 不轮转）
        rotated = _rotate_backups(graph_path, _cfg("MAINTAIN_BACKUP_KEEP", 8))
        g.save()
        report["backup"] = backup
        if rotated:
            report["backup_rotated"] = rotated

    after = {"nodes": len(g.nodes), "edges": len(g.edges),
             "dormant": sum(1 for n in g.nodes.values() if n.get("status") == "dormant")}
    report["after"] = after
    report["seconds"] = round(time.time() - t0, 2)

    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        report["report_path"] = report_path
    return report


def print_report(r):
    print("=" * 74)
    print(f"维护轮 · {r['mode']} —— {os.path.basename(r['graph'])}")
    print("=" * 74)
    rg = r["relay_gap"]
    print(f"relay_gap(自适应) = {rg['value']}  relay_retire = {rg['retire']}"
          f"   （{rg['info']}）")
    b, a = r["before"], r["after"]
    print(f"\n【规模】节点 {b['nodes']} → {a['nodes']}   边 {b['edges']} → {a['edges']}"
          f"   休眠 {b['dormant']} → {a['dormant']}")

    if "decay" in r:
        d = r["decay"]
        print(f"\n【遗忘】衰减 {d['decayed']} 个节点（未用过的）")
        print(f"        本轮转休眠 {d['went_dormant']} 个"
              f"（安全阀{'已触发，只休眠了一部分' if d['dormant_cap_hit'] else '未触发'}）"
              f"，活跃节点原有 {d['active_before']} 个")
    if "prune" in r:
        p = r["prune"]
        print(f"\n【清理】孤点 {len(p['orphans_removed'])} 个"
              f"{'：' + '、'.join(p['orphans_removed'][:6]) if p['orphans_removed'] else ''}")
        print(f"        零长边夹到下限 {p['zero_len_clamped']} 条")
        print(f"        重复/自环边删除 {p['dup_edges_removed']} 条")
        print(f"        无效中继器回收 {len(p['relays_retired'])} 座"
              f"{'：' + '、'.join(p['relays_retired'][:3]) if p['relays_retired'] else ''}")
    if "clusters" in r:
        c = r["clusters"]
        print(f"\n【抽象】候选词组 {c['candidates']} 个，新建抽象节点 {len(c['created'])} 个"
              f"（已有同名跳过 {c['skipped_existing']} 个）")
        for e in c["created"][:10]:
            print(f"        + {e['name']}（收编 {e['members']} 个：{'、'.join(e['sample'])}…）")
        if len(c["created"]) > 10:
            print(f"        … 其余 {len(c['created']) - 10} 个见报告 json")

    print(f"\n【落盘】{('已备份 + 已写回：' + os.path.basename(r['backup'])) if r.get('backup') else 'dry-run，未写任何文件'}"
          f"   耗时 {r['seconds']}s")
    if r.get("backup_rotated"):
        print(f"        备份轮转：删掉最旧的 {len(r['backup_rotated'])} 份"
              f"（保留最近 {_cfg('MAINTAIN_BACKUP_KEEP', 8)} 份）")
    if not r.get("backup"):
        print("        想真跑：python maintenance.py --apply")
    print()


def main():
    ap = argparse.ArgumentParser(description="活图维护轮：遗忘 / 清理 / 抽象")
    ap.add_argument("--graph", default=None, help="图文件（默认 config.GRAPH_FILE）")
    ap.add_argument("--apply", action="store_true", help="真写盘（默认 dry-run，只报告）")
    ap.add_argument("--rounds", type=int, default=1, help="衰减轮数，默认 1")
    ap.add_argument("--only", choices=["decay", "prune", "clusters"], default=None,
                    help="只做其中一项")
    ap.add_argument("--report", default=None, help="把报告写成 json")
    args = ap.parse_args()

    r = maintain(args.graph, apply=args.apply, rounds=args.rounds,
                 only=args.only, report_path=args.report)
    print_report(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
