# -*- coding: utf-8 -*-
"""
概念记忆图 · 体检脚本（只读）

用途
    对 memory_graph.json 做一次全面"体检"，打印报告；可选与基线对比看变化。
    本脚本 **只读** 主图：任何情况下都不会写 memory_graph.json。
    只有显式传 --json / --baseline 时，才会去写那两个输出文件。

体检内容
    规模 / meta / 节点类型·来源·状态分布 / 边关系分布 / 边长统计（含 2.5 阈值）
    数据卫生：孤点、零长边、缺 created_at、重复边
    机制状态：中继器（relay）、休眠节点、usage_count>0、重要性 top10
    机制活跃度判读：根据实测数据推出的人话结论
    变化对比：--compare 或自动发现同目录基线时，输出各项 +N/-N

用法示例
    python graph_health.py
        体检同目录的 memory_graph.json（若同目录已有基线文件，自动附带对比）

    python graph_health.py --graph D:\\path\\memory_graph.json
        指定图文件

    python graph_health.py --json report.json
        把报告另存为 JSON（机器可读）

    python graph_health.py --baseline
        把本次报告存成基线 graph_health_baseline.json（显式写入）

    python graph_health.py --compare graph_health_baseline.json
        与指定基线对比；基线不存在则提示并跳过，不报错

设计约定
    全流程确定性：所有排行都用"值降序 + 名字/ID 升序"做 tie-break，
    不使用 set 直接迭代输出，因此同一份图跑两次结果完全一致。
"""
import argparse
import collections
import json
import os
import statistics
import sys
from datetime import datetime

# 控制台按 UTF-8 输出，遇到怪异字符用 replace 兜底，避免 GBK 控制台崩掉
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass   # 极端环境下 stderr 不支持 reconfigure，忽略即可

# ================= 机制阈值（跟着 config.py / relay_cognition 的自适应走） =================
def effective_relay_gap(lengths):
    """报告里"长边"的判定阈值 = 引擎实际生效的 relay_gap。

    v2.1 起引擎支持 relay_gap="auto"（按全图边长分位数自适应，活图上算出来是 1.0），
    这里读同一份 config 用同样公式算一遍，免得报告里的阈值跟引擎对不上
    （老版本把这个值写死成 2.5，结果结论永远是"触发路径不会命中"）。
    """
    mode, pct = 2.5, 0.98
    try:
        import config                                   # 同目录，正常都能读到
        mode = getattr(config, "RELAY_GAP_MODE", 2.5)
        pct = getattr(config, "RELAY_GAP_PERCENTILE", 0.98)
    except Exception:
        pass
    if isinstance(mode, str) and mode.strip().lower() == "auto" and lengths:
        xs = sorted(lengths)
        idx = min(len(xs) - 1, int(round(float(pct) * (len(xs) - 1))))
        return round(max(xs[idx], 0.6), 3)
    try:
        return float(mode)
    except (TypeError, ValueError):
        return 2.5


RELAY_GAP = 2.5            # 兜底值（config 读不到时用）
LONG_EDGE_THRESHOLD = 2.5  # 兜底值；实际阈值由 effective_relay_gap() 当场算

# 默认文件名（都在脚本同目录）
DEFAULT_GRAPH = "memory_graph.json"
DEFAULT_BASELINE = "graph_health_baseline.json"

HERE = os.path.dirname(os.path.abspath(__file__))


def _fmt(x, nd=3):
    """安全格式化数字：None / 非数字都转成占位符，避免崩"""
    if x is None:
        return "None"
    if isinstance(x, bool):
        return str(x)
    if isinstance(x, (int, float)):
        return f"{x:.{nd}f}"
    return str(x)


def _pct(part, whole):
    """百分比，分母为 0 时返回 0.0"""
    if not whole:
        return 0.0
    return round(part * 100.0 / whole, 2)


def _sort_key_name(item, desc=True):
    """(数值, 名字) 的确定性排序键：数值降序（或升序）+ 名字升序"""
    value, name = item
    key = -(value or 0) if desc else (value or 0)
    return (key, str(name))


def load_graph(path):
    """读图。只读打开，绝不写回。用 utf-8-sig 兼容带 BOM 的文件。"""
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []
    meta = data.get("meta") or {}
    return data, nodes, edges, meta


def percentile(sorted_values, q):
    """
    取分位数（线性插值），q 取 0~1。
    sorted_values 必须是已升序排好的列表。空列表返回 None。
    """
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def analyze(path):
    """
    对图做全量体检，返回一个纯 dict 报告（可直接 json.dump）。
    本函数不做任何写操作。
    """
    data, nodes, edges, meta = load_graph(path)

    # ---------- 规模 ----------
    file_size = os.path.getsize(path)
    n_nodes = len(nodes)
    n_edges = len(edges)
    avg_degree = round(2.0 * n_edges / n_nodes, 4) if n_nodes else 0.0

    # ---------- 索引：id -> node ----------
    node_by_id = {}
    for nd in nodes:
        nid = nd.get("id")
        if nid is not None and nid not in node_by_id:
            node_by_id[nid] = nd

    # ---------- 节点分布 ----------
    type_counter = collections.Counter()
    source_counter = collections.Counter()
    status_counter = collections.Counter()
    for nd in nodes:
        type_counter[str(nd.get("type"))] += 1
        source_counter[str(nd.get("source"))] += 1
        status_counter[str(nd.get("status"))] += 1

    # ---------- 边：关系分布 / 长度 / 度 / 邻接 ----------
    relation_counter = collections.Counter()
    length_raw = []
    degree = collections.Counter()
    adj = collections.defaultdict(set)
    self_loops = 0
    bad_endpoint_edges = 0      # 端点 id 不在 nodes 里的边
    pair_counter = collections.Counter()   # 无向对 -> 边数（查重复边）

    for ed in edges:
        relation_counter[str(ed.get("relation"))] += 1
        length = ed.get("length")
        if isinstance(length, (int, float)) and not isinstance(length, bool):
            length_raw.append(float(length))
        s = ed.get("source_id")
        t = ed.get("target_id")
        if s is None or t is None or s not in node_by_id or t not in node_by_id:
            bad_endpoint_edges += 1
        if s is not None and t is not None:
            degree[s] += 1
            degree[t] += 1
            if s == t:
                self_loops += 1
            adj[s].add(t)
            adj[t].add(s)
            pair_counter[(s, t) if s <= t else (t, s)] += 1

    length_sorted = sorted(length_raw)
    zero_len_edges = sum(1 for x in length_raw if x == 0.0)
    threshold = effective_relay_gap(length_sorted)
    # 注意是"严格大于"：引擎里 `if edge.length <= relay_gap: continue`，
    # 也就是等于门槛算"路已通"，只有超过门槛才算"差距过大"。
    long_edges = sum(1 for x in length_raw if x > threshold)

    length_stats = {
        "count": len(length_sorted),
        "missing": n_edges - len(length_sorted),   # 没有 length 字段或不是数字
        "min": length_sorted[0] if length_sorted else None,
        "median": round(statistics.median(length_sorted), 4) if length_sorted else None,
        "mean": round(statistics.fmean(length_sorted), 4) if length_sorted else None,
        "p90": round(percentile(length_sorted, 0.90), 4) if length_sorted else None,
        "p98": round(percentile(length_sorted, 0.98), 4) if length_sorted else None,
        "max": length_sorted[-1] if length_sorted else None,
        "ge_threshold": long_edges,
        "threshold": threshold,
        "eq_zero": zero_len_edges,
    }

    # ---------- 数据卫生 ----------
    isolated = [nd for nd in nodes if degree.get(nd.get("id"), 0) == 0]
    # 孤点排行也是确定性的：按名字排序
    isolated_names = sorted(str(nd.get("name")) for nd in isolated)
    missing_created = sum(1 for nd in nodes if not nd.get("created_at"))
    dup_pairs = sorted(
        [(k, v) for k, v in pair_counter.items() if v > 1],
        key=lambda kv: (-kv[1], str(kv[0][0]), str(kv[0][1])),
    )
    duplicate_edge_count = sum(v - 1 for _, v in dup_pairs)

    # 最长边取样（长度降序，tie-break 用 id，保证确定性）
    longest_edges = sorted(
        edges,
        key=lambda e: (
            -(float(e.get("length")) if isinstance(e.get("length"), (int, float))
              and not isinstance(e.get("length"), bool) else float("-inf")),
            str(e.get("id")),
        ),
    )[:5]
    longest_edge_list = []
    for e in longest_edges:
        s = e.get("source_id")
        t = e.get("target_id")
        sn = node_by_id.get(s, {}).get("name", s)
        tn = node_by_id.get(t, {}).get("name", t)
        longest_edge_list.append({
            "id": e.get("id"),
            "length": e.get("length"),
            "source": sn,
            "target": tn,
            "relation": e.get("relation"),
        })

    # ---------- 连通分量（用于判读中继器机制有没有工作对象） ----------
    # 注意：relay_cognition._grow_relays 只在 pool（本轮被激活的节点）所在的
    # 不同连通分量之间长桥，代表取"分量内 pool 响应最高者"。
    # 所以没有任何节点被激活的分量，不参与配对，也不会有桥。
    seen = set()
    comp_sizes = []
    comp_with_used = 0        # 含至少一个 usage_count>0 节点的分量数
    for nd in nodes:                      # 按 nodes 原顺序遍历，结果稳定
        nid = nd.get("id")
        if nid is None or nid in seen:
            continue
        stack = [nid]
        seen.add(nid)
        size = 0
        used_inside = 0
        while stack:
            cur = stack.pop()
            size += 1
            if (node_by_id.get(cur, {}).get("usage_count") or 0) > 0:
                used_inside += 1
            for nb in adj.get(cur, ()):   # adj 是 set，但只用于遍历填充，不直接输出
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        comp_sizes.append(size)
        if used_inside:
            comp_with_used += 1
    comp_sizes.sort(reverse=True)

    # ---------- 机制状态：relay ----------
    relay_nodes = []
    for nd in nodes:
        if nd.get("type") != "relay":
            continue
        eps = nd.get("endpoints") or []
        ep_names = []
        if isinstance(eps, (list, tuple)):
            for eid in eps:
                ep_names.append({
                    "id": eid,
                    "name": node_by_id.get(eid, {}).get("name", "(未知/已删除)"),
                })
        relay_nodes.append({
            "id": nd.get("id"),
            "name": nd.get("name"),
            "relay_hits": nd.get("relay_hits", 0),
            "relay_value": nd.get("relay_value"),
            "importance": nd.get("importance"),
            "weight": nd.get("weight"),
            "status": nd.get("status"),
            "endpoints": ep_names,
        })
    relay_nodes.sort(key=lambda r: (-(r.get("relay_hits") or 0), str(r.get("id"))))

    # ---------- 机制状态：休眠 / 使用 / 重要性 ----------
    dormant_count = status_counter.get("dormant", 0)
    dormant_names = sorted(
        str(nd.get("name")) for nd in nodes if nd.get("status") == "dormant"
    )
    used_count = sum(1 for nd in nodes if (nd.get("usage_count") or 0) > 0)

    importance_items = []
    for nd in nodes:
        v = nd.get("importance")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            importance_items.append((float(v), str(nd.get("name"))))
    importance_items.sort(key=lambda t: _sort_key_name(t, desc=True))
    importance_top = [{"name": nm, "importance": round(v, 4)}
                      for v, nm in importance_items[:10]]

    weight_items = []
    for nd in nodes:
        v = nd.get("weight")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            weight_items.append((float(v), str(nd.get("name"))))
    avg_weight = round(statistics.fmean([v for v, _ in weight_items]), 4) \
        if weight_items else None

    # ---------- 组装报告 ----------
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "graph_path": os.path.abspath(path),
        "graph_mtime": datetime.fromtimestamp(
            os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S"),
        "scale": {
            "nodes": n_nodes,
            "edges": n_edges,
            "avg_degree": avg_degree,
            "file_size_bytes": file_size,
            "file_size_mib": round(file_size / 1048576.0, 3),
        },
        "meta": {
            "version": meta.get("version"),
            "updated_at": meta.get("updated_at"),
            "source": meta.get("source"),
            "meta_node_count": meta.get("node_count"),
            "meta_edge_count": meta.get("edge_count"),
            "node_count_matches": meta.get("node_count") == n_nodes,
            "edge_count_matches": meta.get("edge_count") == n_edges,
        },
        "node_types": dict(sorted(type_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
        "node_sources": dict(sorted(source_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
        "node_status": dict(sorted(status_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
        "edge_relations": dict(sorted(relation_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
        "edge_length": length_stats,
        "hygiene": {
            "isolated_nodes": len(isolated),
            "isolated_names_top10": isolated_names[:10],
            "zero_length_edges": zero_len_edges,
            "missing_created_at": missing_created,
            "missing_created_at_pct": _pct(missing_created, n_nodes),
            "duplicate_edges": duplicate_edge_count,
            "duplicate_pairs": len(dup_pairs),
            "self_loops": self_loops,
            "bad_endpoint_edges": bad_endpoint_edges,
        },
        "components": {
            "count": len(comp_sizes),
            "top10_sizes": comp_sizes[:10],
            "singleton_components": sum(1 for s in comp_sizes if s == 1),
            "components_with_used_nodes": comp_with_used,
        },
        "mechanism": {
            "relay_count": len(relay_nodes),
            "relays": relay_nodes,
            "dormant_count": dormant_count,
            "dormant_pct": _pct(dormant_count, n_nodes),
            "more_than_one_edge_used_nodes": used_count,
            "usage_pct": _pct(used_count, n_nodes),
            "avg_weight": avg_weight,
            "importance_top10": importance_top,
            "longest_edges": longest_edge_list,
        },
    }
    report["findings"] = _build_findings(report)
    return report


def _build_findings(rep):
    """
    机制活跃度判读：根据实测数据推出人话结论。
    每条结论都由上面的数字决定，不写死。
    """
    out = []
    mech = rep["mechanism"]
    hyg = rep["hygiene"]
    length = rep["edge_length"]
    comp = rep["components"]
    n_nodes = rep["scale"]["nodes"]
    n_edges = rep["scale"]["edges"]

    # 1) 中继器
    rc = mech["relay_count"]
    if rc == 0:
        out.append(
            f"中继器 0 座：桥梁机制当前没有任何工作对象"
            f"（触发条件是不同连通分量代表之间「无路或直连过长」）"
        )
    else:
        hits = sum((r.get("relay_hits") or 0) for r in mech["relays"])
        vals = [r.get("relay_value") for r in mech["relays"]
                if isinstance(r.get("relay_value"), (int, float))]
        val_desc = f"，中间值 {_fmt(min(vals))}~{_fmt(max(vals))}" if vals else ""
        if hits == 0:
            out.append(
                f"中继器 {rc} 座但累计被借道 0 次：桥已搭好却从没被走过，"
                f"说明信号没走到需要中转的那对节点之间{val_desc}"
            )
        else:
            out.append(
                f"中继器 {rc} 座，累计被借道 {hits} 次{val_desc}：桥梁机制确实工作过"
            )

    # 中继器"工作对象"上限：只有「有节点被激活过」的分量才会进 pool，
    # 才可能被选为代表去和别的分量配对。
    ncomp = comp["count"]
    ncomp_used = comp.get("components_with_used_nodes", ncomp)
    max_pairs = ncomp_used * (ncomp_used - 1) // 2
    sizes_txt = "、".join(str(s) for s in comp["top10_sizes"][:3])
    if len(comp["top10_sizes"]) > 3:
        sizes_txt += "..."
    sizes_part = f"（最大几块 {sizes_txt}）" if sizes_txt else ""
    out.append(
        f"连通分量 {ncomp} 个{sizes_part}，其中 "
        f"{ncomp_used} 个含被激活过的节点；中继器只在「不同分量的代表」之间生长，"
        f"所以实际候选上限是 C({ncomp_used},2)={max_pairs} 对 —— "
        f"这就是桥梁机制的成长天花板"
    )

    # 2) 休眠 / 遗忘
    if mech["dormant_count"] == 0:
        out.append(
            f"全图休眠节点 0 个（active {n_nodes - mech['dormant_count']}/{n_nodes}）："
            f"遗忘机制没有真正跑过，没有任何节点被压到 dormant"
        )
    else:
        out.append(
            f"休眠节点 {mech['dormant_count']} 个，占比 {mech['dormant_pct']}%："
            f"遗忘机制正在生效"
        )

    # 3) 长度阈值：直连过长这条触发路径
    lmax = length["max"]
    if lmax is None:
        out.append("边长数据缺失，无法判断 relay_gap 触发路径")
    elif lmax <= length["threshold"]:
        out.append(
            f"最长边 {_fmt(lmax)} ≤ relay_gap {_fmt(length['threshold'], 2)}，"
            f"全图 0 条边 > {_fmt(length['threshold'], 2)}："
            f"「直连过长」这条触发路径没有素材（只剩「两簇之间完全没边」那条路）"
        )
    else:
        out.append(
            f"有 {length['ge_threshold']} 条边长度 > {_fmt(length['threshold'], 2)}"
            f"（最长 {_fmt(lmax)}）：「直连过长」触发路径是活跃的，这些边就是中继器候选"
        )

    # 4) 使用/激活情况
    upct = mech["usage_pct"]
    if upct == 0:
        out.append("没有任何节点 usage_count>0：整张图从没被激活过，是纯静态数据")
    else:
        out.append(
            f"被执行过（usage_count>0）的节点 {mech['more_than_one_edge_used_nodes']} 个，"
            f"占比 {upct}%：约 {round(100 - upct, 1)}% 的节点从未被复习/激活过"
        )

    # 5) 数据卫生
    notes = []
    if hyg["isolated_nodes"]:
        notes.append(f"孤点 {hyg['isolated_nodes']} 个（完全没有任何边，永远不会被传播到）")
    if hyg["zero_length_edges"]:
        notes.append(f"零长边 {hyg['zero_length_edges']} 条（length=0，关联强到极限，"
                     f"可能是初始值没写进去）")
    if hyg["missing_created_at"]:
        notes.append(f"缺 created_at 的节点 {hyg['missing_created_at']} 个"
                     f"（占 {hyg['missing_created_at_pct']}%，多为 pretrained 老节点）")
    if hyg["duplicate_edges"]:
        notes.append(f"重复边 {hyg['duplicate_edges']} 条（同一对节点之间多于一条边）")
    if n_edges == 0:
        notes.append("全图没有任何边")
    if notes:
        out.append("数据卫生：" + "；".join(notes))
    else:
        out.append("数据卫生：孤点 0、零长边 0、缺 created_at 0、重复边 0，干净")

    # 6) meta 自洽（meta 里根本没写这两个数就不算不一致）
    m = rep["meta"]
    mc, ec = m["meta_node_count"], m["meta_edge_count"]
    if (mc is not None and mc != n_nodes) or (ec is not None and ec != n_edges):
        out.append(
            f"⚠ meta 与实际不一致：meta 记 {mc}/{ec}，"
            f"实际 {n_nodes}/{n_edges}（说明有脚本改过图但没更新 meta）"
        )
    return out


# ================= 打印 =================
def _bar(count, total, width=24):
    """简单的文本占比条"""
    if not total:
        return ""
    filled = int(round(width * count / total))
    return "█" * filled + "·" * (width - filled)


def _dist_section(title, dist, total, unit="个"):
    print(f"\n--- {title} ---")
    if not dist:
        print("  (无)")
        return
    width = max(len(str(k)) for k in dist)
    for k, v in dist.items():
        print(f"  {str(k):<{width}}  {v:>7} {unit}  {_pct(v, total):>6.2f}%  {_bar(v, total)}")


def print_report(rep):
    """把报告打印成人看的格式"""
    s = rep["scale"]
    m = rep["meta"]
    length = rep["edge_length"]
    hyg = rep["hygiene"]
    mech = rep["mechanism"]
    comp = rep["components"]
    n_nodes = s["nodes"]
    n_edges = s["edges"]

    print("=" * 74)
    print("概念记忆图 · 体检报告（只读）")
    print("=" * 74)
    print(f"图文件      : {rep['graph_path']}")
    print(f"图修改时间  : {rep['graph_mtime']}")
    print(f"体检时间    : {rep['generated_at']}")
    print(f"meta.version    : {m['version']}")
    print(f"meta.updated_at : {m['updated_at']}")
    print(f"meta.source     : {m['source']}")

    # ---------- 规模 ----------
    print("\n" + "-" * 74)
    print("【一、规模】")
    print("-" * 74)
    print(f"节点数        : {n_nodes}")
    print(f"边数          : {n_edges}")
    print(f"平均度        : {s['avg_degree']}（2×边数/节点数）")
    print(f"文件大小      : {s['file_size_bytes']} 字节  ({s['file_size_mib']} MiB)")
    print(f"meta 自洽     : 节点 {'✓' if m['node_count_matches'] else '✗ 不一致'}"
          f"（meta={m['meta_node_count']}）  "
          f"边 {'✓' if m['edge_count_matches'] else '✗ 不一致'}"
          f"（meta={m['meta_edge_count']}）")

    # ---------- 分布 ----------
    print("\n" + "-" * 74)
    print("【二、节点分布】")
    print("-" * 74)
    _dist_section("类型分布 (type)", rep["node_types"], n_nodes)
    _dist_section("来源分布 (source)", rep["node_sources"], n_nodes)
    _dist_section("状态分布 (status)", rep["node_status"], n_nodes)

    # ---------- 边 ----------
    print("\n" + "-" * 74)
    print("【三、边】")
    print("-" * 74)
    _dist_section("关系分布 (relation)", rep["edge_relations"], n_edges)
    print("\n--- 边长统计（越小越强） ---")
    print(f"  可统计边数    : {length['count']}"
          + (f"（另有 {length['missing']} 条缺 length 字段）" if length["missing"] else ""))
    print(f"  min           : {_fmt(length['min'])}")
    print(f"  中位数        : {_fmt(length['median'])}")
    print(f"  平均值        : {_fmt(length['mean'])}")
    print(f"  p90           : {_fmt(length['p90'])}")
    print(f"  p98           : {_fmt(length['p98'])}")
    print(f"  max           : {_fmt(length['max'])}")
    print(f"  > {_fmt(length['threshold'], 2)} 的边（当轮 relay_gap 生效值；引擎判据是「超过」）: "
          f"{length['ge_threshold']} 条")
    print(f"  length == 0 的边              : {length['eq_zero']} 条")
    print("\n  最长边 top5：")
    if not mech["longest_edges"]:
        print("    (无)")
    for e in mech["longest_edges"]:
        print(f"    {_fmt(e['length']):>7}  {e['source']} --[{e['relation']}]--> {e['target']}")

    # ---------- 卫生 ----------
    print("\n" + "-" * 74)
    print("【四、数据卫生】")
    print("-" * 74)
    print(f"孤点（无任何边）      : {hyg['isolated_nodes']} 个"
          + (f"（占 {_pct(hyg['isolated_nodes'], n_nodes)}%）" if hyg["isolated_nodes"] else ""))
    if hyg["isolated_names_top10"]:
        print("  前 10 个名字：")
        for nm in hyg["isolated_names_top10"]:
            print(f"    - {nm}")
    print(f"length == 0 的边      : {hyg['zero_length_edges']} 条")
    print(f"缺 created_at 的节点  : {hyg['missing_created_at']} 个"
          f"（占 {hyg['missing_created_at_pct']}%）")
    print(f"重复边（同一对节点>1）: {hyg['duplicate_edges']} 条"
          f"（涉及 {hyg['duplicate_pairs']} 对节点）")
    print(f"自环边                : {hyg['self_loops']} 条")
    print(f"端点失效的边          : {hyg['bad_endpoint_edges']} 条")
    print(f"连通分量              : {comp['count']} 个"
          f"（其中单点分量 {comp['singleton_components']} 个，"
          f"含被激活节点的 {comp['components_with_used_nodes']} 个）")
    print(f"  最大几块大小        : {comp['top10_sizes']}")

    # ---------- 机制 ----------
    print("\n" + "-" * 74)
    print("【五、机制状态】")
    print("-" * 74)
    print(f"中继器 relay 节点数   : {mech['relay_count']}")
    if mech["relays"]:
        for r in mech["relays"]:
            eps = r["endpoints"]
            ep_txt = " <-> ".join(f"{e['name']}({e['id']})" for e in eps) if eps else "(无 endpoints)"
            print(f"    · {r['name']}  id={r['id']}")
            print(f"      relay_hits={r['relay_hits']}  relay_value={_fmt(r['relay_value'])}"
                  f"  weight={_fmt(r['weight'])}  importance={_fmt(r['importance'])}"
                  f"  status={r['status']}")
            print(f"      两端: {ep_txt}")
    else:
        print("    (无)")
    print(f"\n休眠节点 dormant      : {mech['dormant_count']} 个"
          f"（占 {mech['dormant_pct']}%）")
    print(f"usage_count>0 的节点  : {mech['more_than_one_edge_used_nodes']} 个"
          f"（占 {mech['usage_pct']}%）")
    print(f"平均 weight           : {_fmt(mech['avg_weight'])}")
    print("\n重要性 importance top10：")
    for i, it in enumerate(mech["importance_top10"], 1):
        print(f"  {i:>2}. {_fmt(it['importance'])}  {it['name']}")

    # ---------- 判读 ----------
    print("\n" + "-" * 74)
    print("【六、机制活跃度判读】")
    print("-" * 74)
    for i, line in enumerate(rep["findings"], 1):
        print(f"  {i}) {line}")


def print_compare(rep, base, base_path):
    """打印与基线的变化量"""
    print("\n" + "-" * 74)
    print("【七、与基线对比】")
    print("-" * 74)
    print(f"基线文件 : {os.path.abspath(base_path)}")
    print(f"基线时间 : {base.get('generated_at')}（图当时 updated_at="
          f"{(base.get('meta') or {}).get('updated_at')}）")
    print(f"当前时间 : {rep['generated_at']}（图当前 updated_at={rep['meta']['updated_at']}）")

    def _get(r, *keys, default=None):
        cur = r
        for k in keys:
            if not isinstance(cur, dict):
                return default
            cur = cur.get(k)
            if cur is None:
                return default
        return cur

    rows = [
        ("节点数", _get(base, "scale", "nodes"), _get(rep, "scale", "nodes")),
        ("边数", _get(base, "scale", "edges"), _get(rep, "scale", "edges")),
        ("孤点数", _get(base, "hygiene", "isolated_nodes"),
         _get(rep, "hygiene", "isolated_nodes")),
        ("休眠节点数", _get(base, "mechanism", "dormant_count"),
         _get(rep, "mechanism", "dormant_count")),
        ("中继器数", _get(base, "mechanism", "relay_count"),
         _get(rep, "mechanism", "relay_count")),
        (f"长度>生效门槛的边数",
         _get(base, "edge_length", "ge_threshold"),
         _get(rep, "edge_length", "ge_threshold")),
        ("length=0 的边数", _get(base, "edge_length", "eq_zero"),
         _get(rep, "edge_length", "eq_zero")),
        ("缺 created_at 节点数", _get(base, "hygiene", "missing_created_at"),
         _get(rep, "hygiene", "missing_created_at")),
        ("重复边数", _get(base, "hygiene", "duplicate_edges"),
         _get(rep, "hygiene", "duplicate_edges")),
        ("usage_count>0 节点数", _get(base, "mechanism", "more_than_one_edge_used_nodes"),
         _get(rep, "mechanism", "more_than_one_edge_used_nodes")),
        ("连通分量数", _get(base, "components", "count"),
         _get(rep, "components", "count")),
        ("最长边 max", _get(base, "edge_length", "max"), _get(rep, "edge_length", "max")),
        ("meta.updated_at", _get(base, "meta", "updated_at"), _get(rep, "meta", "updated_at")),
    ]

    def _is_num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def _cell(v, width=14):
        """数字按整数/小数分别格式化；超宽字符串截断，保证表格不串列"""
        if _is_num(v):
            txt = f"{v:d}" if float(v).is_integer() else f"{v:.3f}"
        else:
            txt = str(v)
        if len(txt) > width:
            txt = txt[:width - 1] + "…"
        return f"{txt:>{width}}"

    print(f"\n  {'指标':<22}{'基线':>14}{'当前':>14}{'变化':>12}")
    print("  " + "-" * 64)
    for name, old, new in rows:
        d_txt = ""
        if _is_num(old) and _is_num(new):
            delta = new - old
            if float(delta).is_integer():
                d_txt = f"{int(delta):+d}"
            else:
                d_txt = f"{delta:+.3f}"
            if delta == 0:
                d_txt = "0"
        else:
            d_txt = "—" if old == new else "变了"
        print(f"  {name:<22}{_cell(old)}{_cell(new)}{d_txt:>12}")

    # 变化摘要
    changes = []
    for name, old, new in rows[:8]:
        if _is_num(old) and _is_num(new):
            d = int(new) - int(old)
            if d:
                changes.append(f"{name} {d:+d}")
    print("\n  变化摘要：" + ("；".join(changes) if changes else "关键指标全部无变化"))


def print_auto_hint(baseline_path, exists):
    """结束时的询问式提示（只打印，不交互、不写文件）"""
    print("\n" + "-" * 74)
    if exists:
        print(f"提示：同目录已有基线 {os.path.basename(baseline_path)}"
              f"（本次已自动对比，未改动它）")
    else:
        print(f"提示：还没有基线文件。想以后能看变化，可运行："
              f"\n      python {os.path.basename(__file__)} --baseline")
    print("（本脚本只读，未写入 memory_graph.json；本次没有生成任何新文件）")


# ================= 入口 =================
def main(argv=None):
    parser = argparse.ArgumentParser(
        description="概念记忆图体检脚本（只读，不会修改主图）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python graph_health.py\n"
               "  python graph_health.py --json report.json\n"
               "  python graph_health.py --baseline\n"
               "  python graph_health.py --compare graph_health_baseline.json\n",
    )
    parser.add_argument("--graph", default=None,
                        help=f"图文件路径（默认：脚本同目录的 {DEFAULT_GRAPH}）")
    parser.add_argument("--json", default=None, dest="json_out",
                        help="把本次报告写成 JSON 到该路径")
    parser.add_argument("--baseline", nargs="?", const=DEFAULT_BASELINE, default=None,
                        help=f"把本次报告存成基线（默认文件名 {DEFAULT_BASELINE}）")
    parser.add_argument("--compare", default=None,
                        help="与指定基线文件对比并打印变化；基线不存在则提示后跳过")
    parser.add_argument("--no-auto-compare", action="store_true",
                        help="即使同目录有基线也不自动对比")
    args = parser.parse_args(argv)

    graph_path = args.graph or os.path.join(HERE, DEFAULT_GRAPH)
    if not os.path.isfile(graph_path):
        print(f"[错误] 找不到图文件：{os.path.abspath(graph_path)}", file=sys.stderr)
        return 2

    # ---- 体检（只读） ----
    try:
        rep = analyze(graph_path)
    except json.JSONDecodeError as ex:
        print(f"[错误] 图文件不是合法 JSON：{ex}", file=sys.stderr)
        return 3
    except OSError as ex:
        print(f"[错误] 读取图文件失败：{ex}", file=sys.stderr)
        return 4

    print_report(rep)

    # ---- 对比：显式 --compare 优先，其次自动发现同目录基线 ----
    baseline_path = args.compare
    auto = False
    if baseline_path is None and not args.no_auto_compare:
        candidate = os.path.join(HERE, DEFAULT_BASELINE)
        if os.path.isfile(candidate):
            baseline_path = candidate
            auto = True

    base_exists = False
    if baseline_path:
        if os.path.isfile(baseline_path):
            try:
                with open(baseline_path, "r", encoding="utf-8") as f:
                    base = json.load(f)
                print_compare(rep, base, baseline_path)
                base_exists = True
            except (OSError, json.JSONDecodeError) as ex:
                print(f"\n[提示] 基线文件无法读取，已跳过对比：{ex}")
                base_exists = False
                baseline_path = baseline_path
        else:
            print(f"\n[提示] 基线文件不存在，已跳过对比：{os.path.abspath(baseline_path)}")
            print(f"       现在没有对比数据。想建立基线请运行："
                  f"python {os.path.basename(__file__)} --baseline")

    # ---- 落盘：只有显式传参才写 ----
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        print(f"\n[已写出] 报告 JSON -> {os.path.abspath(args.json_out)}")

    wrote_baseline = None
    if args.baseline:
        with open(args.baseline, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        wrote_baseline = os.path.abspath(args.baseline)
        print(f"[已写出] 基线 -> {wrote_baseline}")

    # ---- 结束提示（默认行为，只打印一行，不交互） ----
    if not args.no_auto_compare:
        if args.baseline:
            print("\n" + "-" * 74)
            print(f"提示：基线已保存到 {os.path.basename(args.baseline)}，"
                  f"下次运行会自动与它对比。")
            print("（本脚本只读，未写入 memory_graph.json）")
        elif not base_exists and baseline_path is None:
            print_auto_hint(os.path.join(HERE, DEFAULT_BASELINE), False)
        elif base_exists and auto:
            print("\n" + "-" * 74)
            print(f"提示：以上「与基线对比」是自动发现的 {os.path.basename(baseline_path)}"
                  f"（未改动它）。想刷新基线请运行 --baseline。")
            print("（本脚本只读，未写入 memory_graph.json）")

    return 0


if __name__ == "__main__":
    sys.exit(main())
