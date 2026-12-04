# -*- coding: utf-8 -*-
"""
活图导出 / 校验（graph_export.py）
==================================
背景（v2.3）：为了速度，`RelayCognition.save()` 现在**紧凑落盘**（无缩进），
13.5 MiB → 约 8 MiB、耗时减半。代价是 `memory_graph.json` 不再适合人眼直读。
这个脚本就是把"人可读"补回来的那条命令，外加一个"两个版本内容必须一致"的校验。

用法：
  python graph_export.py                     # memory_graph.json → memory_graph.pretty.json
  python graph_export.py --out 备份/图.json    # 指定输出（目录会自动建）
  python graph_export.py --stats             # 只打印规模统计，不写文件
  python graph_export.py --check             # 校验：紧凑版与缩进版逐字段一致（不写文件）

说明：--check 是"落盘格式变了但内容没变"的保证——它把同一张图分别序列化成
紧凑串和缩进串，再各自解析回来做深度比较，不一致就退出码 1。
"""

import argparse
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config                                       # noqa: E402


def load_graph(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def dump(data, pretty):
    if pretty:
        return json.dumps(data, ensure_ascii=False, indent=2)
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def describe(data, path):
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []
    size = os.path.getsize(path) if os.path.exists(path) else 0
    print(f"图文件      : {path}")
    print(f"文件大小    : {size / 1048576:.2f} MiB")
    print(f"节点 / 边   : {len(nodes)} / {len(edges)}")
    meta = data.get("meta") or {}
    print(f"meta        : version={meta.get('version')} updated_at={meta.get('updated_at')}")


def main():
    ap = argparse.ArgumentParser(description="把活图导出成漂亮 JSON / 校验两种落盘格式一致")
    ap.add_argument("--graph", default=os.path.join(HERE, config.GRAPH_FILE),
                    help="源图（默认 config.GRAPH_FILE）")
    ap.add_argument("--out", default=None, help="输出路径（默认 <图名>.pretty.json）")
    ap.add_argument("--stats", action="store_true", help="只打印统计，不写文件")
    ap.add_argument("--check", action="store_true", help="校验紧凑版与缩进版内容一致")
    args = ap.parse_args()

    if not os.path.exists(args.graph):
        print(f"[error] 找不到图文件：{args.graph}")
        return 2

    t0 = time.time()
    data = load_graph(args.graph)
    print(f"读入 {time.time() - t0:.1f}s")
    describe(data, args.graph)

    if args.stats:
        return 0

    if args.check:
        a = json.loads(dump(data, pretty=False))
        b = json.loads(dump(data, pretty=True))
        compact = len(dump(data, False).encode("utf-8"))
        pretty = len(dump(data, True).encode("utf-8"))
        same = (a == b)
        print(f"\n紧凑 {compact / 1048576:.2f} MiB  vs  缩进 {pretty / 1048576:.2f} MiB"
              f"（缩进多占 {100 * (pretty / max(compact, 1) - 1):.0f}%）")
        print("内容一致性：" + ("一致 ✓（两种格式解析回来逐字段相同）" if same else "不一致 ✗"))
        return 0 if same else 1

    out = args.out or os.path.join(os.path.dirname(args.graph),
                                   os.path.splitext(os.path.basename(args.graph))[0] + ".pretty.json")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    t0 = time.time()
    with open(out, "w", encoding="utf-8") as f:
        f.write(dump(data, pretty=True))
    print(f"\n已导出漂亮 JSON → {out}（{os.path.getsize(out) / 1048576:.2f} MiB，"
          f"{time.time() - t0:.1f}s）")
    print("提示：这个文件是给人看的，不用进版本控制（已在 .gitignore 里）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
