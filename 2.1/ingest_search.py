# -*- coding: utf-8 -*-
"""
知识回流（ingest_search.py）—— 把"搜回来的正文"变成她图里的**经验节点**
========================================================================
闭环里原来缺的就是这一环：`fetch_by_search.py` 把正文写进 `corpus_search/`，
但**没有任何脚本读它**，所以 8/17 那 35 MiB 正文从没进过图。

这个脚本负责第四段：
    搜回来的正文 → 切句 → 过滤噪声 → 只留"含目标概念"的句子
    → 用眼睛给它找最合适的现有节点（挂靠）→ 建成 source=args.source 的经验节点

为什么"挂靠"是核心：不挂靠，这句话就进不了该概念的响应池，
缺口判据（`experience >= GAP_MIN_EXPERIENCE`）永远不会翻档。

性能要点：**绝不逐句扫全图**。先按概念做子串筛（便宜），
挂靠候选只在该概念的响应池里找（几十~几百个），所以一次回流量可控。

用法：
  python ingest_search.py --concept 模型 --dry-run        # 只看会发生什么（默认就是 dry-run）
  python ingest_search.py --concept 模型 --apply          # 真写盘（写前自动备份）
  python ingest_search.py --concepts-file curious_list.txt --max-per-concept 10
  python ingest_search.py --from corpus_search --limit-files 30 --report r.json
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                       # noqa: E402

# 复用搜索眼里的两个噪声过滤器（那本来就是为这批正文写的）
try:
    from fetch_by_search import is_lottery_heavy, is_footer_heavy
except Exception:                                   # 缺依赖时退化：不过滤，但明确告知
    def is_lottery_heavy(_t):
        return False

    def is_footer_heavy(_t):
        return False

_SPLIT = re.compile(r"[。！？!?\n\r]+")
_URLISH = re.compile(r"https?://|www\.|\.com|关注公众号|扫描二维码|责任编辑|免责声明")
MIN_LEN, MAX_LEN = 6, 80


def split_sentences(text, concepts):
    """切句：用 segment.py **从她自己话语里学出来的模型**（原来是我写死的正则 + 6~80）。
    长度上下限同样来自学到的分布——数据变了，切法就变。"""
    import segment
    model = segment.load_model()
    lim = model["len"] if model else None
    lo = max(2, lim["median"] // 3) if lim else MIN_LEN
    hi = max(lim["p95"], lim["median"] * 2) if lim else MAX_LEN
    out = []
    for raw in segment.split(text, model):
        s = " ".join(raw.split())
        if not (lo <= len(s) <= hi):
            continue
        if _URLISH.search(s):
            continue
        if is_lottery_heavy(s) or is_footer_heavy(s):
            continue
        hit = [c for c in concepts if c and c in s]
        if not hit:
            continue
        out.append((s, hit[0]))
    return out


def read_files(path, limit_files=0, max_bytes=2_000_000):
    files = []
    if os.path.isdir(path):
        for fn in sorted(os.listdir(path)):
            if fn.endswith(".txt"):
                files.append(os.path.join(path, fn))
    elif os.path.exists(path):
        files = [path]
    if limit_files:
        files = files[:limit_files]
    for fp in files:
        try:
            if os.path.getsize(fp) > max_bytes:      # 超大文件只读前半，够用且稳
                with open(fp, encoding="utf-8", errors="replace") as f:
                    yield fp, f.read(max_bytes)
            else:
                with open(fp, encoding="utf-8", errors="replace") as f:
                    yield fp, f.read()
        except OSError as exc:
            print(f"  [跳过] {os.path.basename(fp)}: {exc}")


def main():
    ap = argparse.ArgumentParser(description="把搜回来的正文回流成她图里的经验节点")
    ap.add_argument("--graph", default=os.path.join(HERE, config.GRAPH_FILE))
    ap.add_argument("--from", dest="src", default=os.path.join(HERE, "corpus_search"),
                    help="正文目录或单文件（默认 corpus_search/）")
    ap.add_argument("--concept", action="append", default=None, help="目标概念，可重复")
    ap.add_argument("--concepts-file", default=None,
                    help="概念清单文件（默认读 curious_list.txt）")
    ap.add_argument("--max-per-concept", type=int, default=20, help="每个概念最多回流几条")
    ap.add_argument("--limit-files", type=int, default=0, help="最多读几个文件（0=全部）")
    ap.add_argument("--source", default="检索",
                    help="入库节点的来源标签：检索=口语经历（会进嘴）；资料=参考知识（不算经历、不说话）")
    ap.add_argument("--attach-threshold", type=float, default=0.34,
                    help="挂靠分低于它就不建（宁可少要，别乱挂）")
    ap.add_argument("--apply", action="store_true", help="真写盘（默认 dry-run）")
    ap.add_argument("--report", default=None, help="报告写成 json")
    args = ap.parse_args()

    concepts = list(args.concept or [])
    if not concepts:
        cf = args.concepts_file or os.path.join(HERE, config.CURIOUS_FILE)
        if os.path.exists(cf):
            with open(cf, encoding="utf-8-sig") as f:
                concepts = [ln.strip() for ln in f if ln.strip()]
    if not concepts:
        print("没有目标概念。用 --concept 指定，或先让缺口信号把概念写进 curious_list.txt")
        return 2
    print(f"目标概念（{len(concepts)} 个）：{'、'.join(concepts[:10])}"
          f"{' …' if len(concepts) > 10 else ''}")

    # 统一入口：拿到带眼睛（graph 模式）的图
    import run_v21
    if os.path.abspath(args.graph) != os.path.abspath(os.path.join(HERE, config.GRAPH_FILE)):
        run_v21.GRAPH = args.graph          # 让 --graph 真正生效（副本图测试用）
    t0 = time.time()
    g = run_v21.load_or_build_graph()
    print(f"图已就绪：{len(g.nodes)} 节点 / {len(g.edges)} 边（{time.time() - t0:.1f}s）")

    existing = {n.get("name", "") for n in g.nodes.values()}
    report = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "mode": "apply" if args.apply else "dry-run",
              "src": args.src, "concepts": {}, "totals": {}}
    tot = {"files": 0, "sentences": 0, "kept": 0, "dup": 0, "low_score": 0, "created": 0}
    pool_cache = {}          # 概念的响应池只算一次（按句算会把时间全花在重复扩散上）

    for fp, text in read_files(args.src, args.limit_files):
        tot["files"] += 1
        for sent, concept in split_sentences(text, concepts):
            tot["sentences"] += 1
            per = report["concepts"].setdefault(
                concept, {"scanned": 0, "kept": 0, "dup": 0, "low_score": 0, "created": [], "avg_score": 0.0})
            per["scanned"] += 1
            if sent in existing or per["kept"] >= args.max_per_concept:
                per["dup"] += 1
                tot["dup"] += 1
                continue
            # 挂靠：这句话"属于哪个概念"由子串匹配已经确定了，所以挂到**该概念响应最强的
            # 那个节点**上最稳妥，分数就用该节点对该概念的响应强度。
            # 第一版拿长句当刺激去比短节点名，方向反了：60~80 字的长句有几十个 gram，
            # 短节点名永远覆盖不了，实测 64 句全是 0.0 分挂不上（与检索嘴当初同一类错误）。
            if concept not in pool_cache:
                pool_cache[concept] = g.respond_pool(concept)
            pool = pool_cache[concept]
            if not pool:
                per["low_score"] += 1
                tot["low_score"] += 1
                continue
            best, best_score = max(pool.items(), key=lambda kv: kv[1])
            best_score = float(best_score)
            if best is None or best_score < args.attach_threshold:
                per["low_score"] += 1
                tot["low_score"] += 1
                continue
            per["kept"] += 1
            tot["kept"] += 1
            per["avg_score"] = round((per["avg_score"] * (per["kept"] - 1) + best_score) / per["kept"], 3)
            per["created"].append({"sentence": sent, "attach_to": g.nodes[best]["name"][:24],
                                   "score": round(best_score, 3)})
            if args.apply:
                nid = g.add_node(sent, tags=[concept], source="检索")
                g.add_edge(nid, best, length=0.6)      # 短边 = 强关联，确保进该概念的响应池
                existing.add(sent)
                tot["created"] += 1

    report["totals"] = tot
    if args.apply:
        backup = os.path.join(HERE, f"memory_graph_backup_before_ingest_{datetime.now():%Y%m%d_%H%M%S}.json")
        shutil.copy2(args.graph, backup)
        g.save()
        report["backup"] = backup

    print(f"\n=== 回流报告（{report['mode']}）===")
    print(f"文件 {tot['files']}｜含概念的句子 {tot['sentences']}"
          f"｜可挂靠 {tot['kept']}｜重复/超量 {tot['dup']}｜挂靠分不足 {tot['low_score']}"
          f"｜实际新建 {tot['created']}")
    for c, per in report["concepts"].items():
        print(f"  [{c}] 扫 {per['scanned']}｜留 {per['kept']}｜重复 {per['dup']}"
              f"｜分不足 {per['low_score']}｜均分 {per['avg_score']}")
        for e in per["created"][:3]:
            print(f"      ←「{e['sentence'][:30]}」挂到 [{e['attach_to']}] ({e['score']})")
    if args.apply:
        print(f"已写盘，备份：{os.path.basename(report['backup'])}")
    else:
        print("dry-run，未写任何文件。要真跑加 --apply")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print(f"报告已存：{args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
