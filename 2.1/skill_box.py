# -*- coding: utf-8 -*-
"""
技能记忆盒子 · 通用机制
========================
把一个「技能」的记忆子图封存成独立文件（盒子），需要时整体嫁接到
任意目标认知图上——接上就会，不用从头学。

设计要点：
  1. 盒子只封内容节点 + 子图内部边；中继器(relay)不带走
     （relay 的 endpoints 指向外部节点，带走必悬空；接上后差距大，
      目标图自己会长新中继器——自组织不需要搬桥）
  2. 记忆痕迹保留：importance / usage_count / last_active / weight /
     confidence 原样带走，让技能"接上就会"（重要性高的节点响应更强）
  3. 嫁接查重按 name：目标图已有同名节点 → 只合并 tags，不重复建
  4. 嫁接自动挂靠：新节点按 tags 匹配目标图 cluster，连短边
     （与 add_memory 的挂靠逻辑一致）
  5. 盒子是纯数据文件，导出不改原图、导入不写目标图之外的任何东西

盒子文件格式：
{
  "box": {"version","kind","title","desc","origin","seeds",
          "node_count","edge_count","exported_at"},
  "nodes": [ {…节点字段原样…}, … ],
  "edges": [ {…内部边字段原样…}, … ]
}
"""
import json
import os
from collections import deque
from datetime import datetime

BOX_VERSION = "1.0"
BOX_KIND = "skill"

# 随盒带走的节点字段（记忆痕迹），其余如 excitation 之类的瞬时量不带走
_KEEP_NODE_FIELDS = (
    "id", "name", "type", "content", "source", "tags",
    "confidence", "weight", "usage_count", "last_active",
    "status", "importance", "created_at",
)
# 随盒带走的边字段
_KEEP_EDGE_FIELDS = ("id", "source_id", "target_id", "relation", "length", "hits", "created_at")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _find_seed_nodes(g, seeds):
    """按 name/tags 子串匹配定位种子节点，返回 [(nid, 命中关键词), …]"""
    found = []
    seen = set()
    for kw in seeds:
        kw = str(kw).strip()
        if not kw:
            continue
        for nid, n in g.nodes.items():
            if n.get("type") == "relay":
                continue
            name = n.get("name") or ""
            tags = n.get("tags") or []
            if kw in name or kw in tags:
                if nid not in seen:
                    seen.add(nid)
                    found.append((nid, kw))
    return found


def _collect_subgraph(g, seed_ids, hops, max_length=None):
    """BFS 收集子图：内容节点 + 内部边。返回 (node_ids, edge_ids)

    max_length：超过此长度的弱关联边不跨（默认 relay_gap=差距过大阈值），
    保证盒子只收强关联的"技能本体"，不带无关弱邻接。
    """
    if max_length is None:
        max_length = getattr(g, "relay_gap", 2.5)
    inside = set(seed_ids)
    frontier = deque(seed_ids)
    for _ in range(hops):
        if not frontier:
            break
        nxt = []
        for nid in frontier:
            for nb, e in g.neighbors(nid):
                if nb in inside or g.is_relay(nb) or g.is_relay(nid):
                    continue          # 中继器不带走
                if e.get("length", 1.0) > max_length:
                    continue          # 弱关联边不跨，技能盒只收强关联
                inside.add(nb)
                nxt.append(nb)
        frontier = deque(nxt)

    edge_ids = []
    for eid, e in g.edges.items():
        if e["source_id"] in inside and e["target_id"] in inside:
            edge_ids.append(eid)
    return inside, edge_ids


def export_skill_box(g, seeds, out_path, title="", desc="", hops=2, max_length=None):
    """
    封存：把以 seeds（名称/标签关键词）为中心、hops 跳内的技能子图
    打包成独立盒子文件。不改动原图。

    max_length：弱关联截断阈值（默认取图的中继差距阈值 relay_gap）。

    返回报告 dict。
    """
    found = _find_seed_nodes(g, seeds)
    if not found:
        raise ValueError("没有匹配到任何种子节点：%s" % seeds)

    seed_ids = {nid for nid, _ in found}
    node_ids, edge_ids = _collect_subgraph(g, seed_ids, hops, max_length)

    nodes = []
    for nid in sorted(node_ids):
        n = g.nodes.get(nid)
        if not n:
            continue
        nodes.append({k: n[k] for k in _KEEP_NODE_FIELDS if k in n})

    edges = []
    for eid in sorted(edge_ids):
        e = g.edges.get(eid)
        if not e:
            continue
        edges.append({k: e[k] for k in _KEEP_EDGE_FIELDS if k in e})

    if not title:
        # 自动起名：种子节点的名称串
        names = [g.nodes[nid].get("name", "") for nid, _ in found][:3]
        title = "+".join(n for n in names if n) or "未命名技能"

    box = {
        "box": {
            "version": BOX_VERSION,
            "kind": BOX_KIND,
            "title": title,
            "desc": desc,
            "origin": getattr(g, "path", ""),
            "seeds": [str(s) for s in seeds],
            "node_count": len(nodes),
            "edge_count": len(edges),
            "exported_at": _now(),
        },
        "nodes": nodes,
        "edges": edges,
    }

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(box, f, ensure_ascii=False, indent=2)

    return {
        "box": out_path,
        "title": title,
        "seeds": [s for s in seeds],
        "seed_nodes": len(found),
        "nodes": len(nodes),
        "edges": len(edges),
        "hops": hops,
    }


def peek_skill_box(box_path):
    """预览盒子：不导入，只看内容。"""
    with open(box_path, "r", encoding="utf-8") as f:
        box = json.load(f)
    names = [n.get("name", "") for n in box.get("nodes", [])]
    return {
        "title": box["box"].get("title"),
        "desc": box["box"].get("desc"),
        "origin": box["box"].get("origin"),
        "exported_at": box["box"].get("exported_at"),
        "seeds": box["box"].get("seeds"),
        "node_count": box["box"].get("node_count"),
        "edge_count": box["box"].get("edge_count"),
        "node_names": names[:20],
        "total_nodes": len(box.get("nodes", [])),
    }


def import_skill_box(g, box_path, attach=True):
    """
    嫁接：把盒子里的技能记忆接到目标图 g 上。
      - 同名节点（name 相同）→ 合并 tags，不重复建
      - 新节点 → 按原样重建，记忆痕迹（importance/usage_count 等）保留
      - 内部边 → 按原样重建（length/hits 保留）
      - attach=True → 新节点按 tags 挂靠目标图 cluster（连短边）

    返回报告 dict。不写盘（调用方自己 g.save()）。
    """
    with open(box_path, "r", encoding="utf-8") as f:
        box = json.load(f)

    title = box["box"].get("title", "未命名技能")
    old_id_map = {}        # 盒内旧 id -> 目标图新 id
    created, merged, skipped = [], [], []
    relabel = {}           # 新 id -> tags，用于挂靠

    # 1) 节点：查重 → 重建/合并
    for n in box.get("nodes", []):
        name = n.get("name", "")
        nid = None
        for gid, gn in g.nodes.items():
            if (gn.get("name") or "") == name and not g.is_relay(gid):
                nid = gid
                break
        if nid is not None:
            old = set(n.get("tags") or [])
            g.nodes[nid]["tags"] = sorted(set((g.nodes[nid].get("tags") or [])) | old)
            merged.append({"id": nid, "name": name, "merged_tags": sorted(old)})
        elif not name:
            skipped.append(n)
        else:
            nid = g.add_node(
                name=name,
                ntype=n.get("type", "leaf"),
                content=n.get("content", ""),
                tags=list(n.get("tags") or []),
                source=n.get("source", "技能盒子"),
                importance=n.get("importance", 0.1),
            )
            # 回填记忆痕迹（add_node 是默认值，这里按盒子原样恢复）
            for k in ("confidence", "weight", "usage_count", "last_active",
                      "status", "created_at"):
                if k in n:
                    g.nodes[nid][k] = n[k]
            created.append({"id": nid, "name": name})
            relabel[nid] = list(n.get("tags") or [])

        old_id_map[n.get("id")] = nid

    # 2) 内部边：两端都在盒内 → 原样重建（跳过已存在的同对边）
    edge_created, edge_merged = 0, 0
    for e in box.get("edges", []):
        a, b = old_id_map.get(e.get("source_id")), old_id_map.get(e.get("target_id"))
        if not a or not b or a == b:
            continue
        if g.get_edge(a, b) is None:
            g.add_edge(a, b, length=e.get("length", 1.0))
            g.edges[list(g.edges.keys())[-1]]["hits"] = e.get("hits", 0)
            edge_created += 1
        else:
            edge_merged += 1

    # 3) 挂靠：新节点按 tags 连到目标图 cluster（短边 0.45）
    #    hit >= 1 即挂靠（比 add_memory 的 hit>1 更宽松：技能盒子是整体嫁接，
    #    单标签重叠也应挂到对应话题簇）
    attached = 0
    if attach:
        for nid, tags in relabel.items():
            if not tags:
                continue
            best, best_len = None, 0.0
            for cid, cn in g.nodes.items():
                if cn.get("type") != "cluster":
                    continue
                t2 = set(cn.get("tags") or [])
                hit = len(t2 & set(tags))
                if hit and hit > best_len:
                    best, best_len = cid, hit
            if best and g.get_edge(nid, best) is None:
                g.add_edge(nid, best, length=0.45)
                attached += 1

    return {
        "box": os.path.basename(box_path),
        "title": title,
        "created": len(created),
        "merged": len(merged),
        "skipped": len(skipped),
        "edges_created": edge_created,
        "edges_merged": edge_merged,
        "attached_clusters": attached,
        "created_names": [c["name"] for c in created][:20],
        "merged_names": [m["name"] for m in merged][:20],
    }


if __name__ == "__main__":
    print("技能记忆盒子 v%s · 模块自检" % BOX_VERSION)
    print("API: export_skill_box(g, seeds, out, title=, desc=, hops=)")
    print("     peek_skill_box(box) / import_skill_box(g, box, attach=True)")
