# -*- coding: utf-8 -*-
"""
重要节点框架 · 遗忘机制（最小版）

类神经元对应关系：
  - usage_count  : 被激活/复习的次数（记忆强度）
  - last_active  : 上次被激活的时间
  - weight       : 当前记忆强度（可衰减/恢复）
  - dormant      : 长期不用，权重跌破阈值的节点进入休眠（不参与传播）

遗忘曲线（指数遗忘）：
  retention = exp(-λ * 天数)        λ = ln(2) / 半衰期
  weight'   = base_weight * retention

复习（recall）：
  节点被传播激活时 usage_count+1、last_active=now、权重恢复，
  模拟"重新想起一次，记忆变强"。
"""
import json
import math
import os
from datetime import datetime, timedelta


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class ForgettingCurve:
    def __init__(self, path="demo_cluster.json", half_life_days=30.0,
                 dormant_weight=0.2, base_weight=0.5):
        """
        half_life_days : 记忆半衰期（天数），权重降到一半所需时间
        dormant_weight : 权重低于它则节点进入休眠
        base_weight    : 复习后恢复到的权重
        """
        self.path = path
        self.lam = math.log(2) / half_life_days
        self.dormant_weight = dormant_weight
        self.base_weight = base_weight

    def _load(self):
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def retention(self, days):
        """遗忘曲线保留率：0~1"""
        return math.exp(-self.lam * max(days, 0))

    def apply(self, now=None):
        """对全部节点执行一轮遗忘：衰减权重、标记休眠。返回报告"""
        now = now or datetime.now()
        data = self._load()
        report = {"decayed": [], "dormant": []}
        for n in data["nodes"]:
            last = n.get("last_active") or n.get("created_at")
            if not last:
                continue
            try:
                last_dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            days = (now - last_dt).total_seconds() / 86400.0
            if days < 0:
                days = 0
            w = n.get("weight", 0.5)
            new_w = round(w * self.retention(days), 3)
            n["weight"] = new_w
            if new_w < self.dormant_weight:
                n["status"] = "dormant"
                report["dormant"].append(n["name"])
            else:
                n["status"] = "active"
                report["decayed"].append((n["name"], w, new_w))
        data["meta"]["updated_at"] = _now()
        self._save(data)
        return report

    def recall(self, node_id, now=None):
        """复习：被传播激活时调用。使用+1、刷新时间、权重恢复。返回新节点"""
        now = now or datetime.now()
        data = self._load()
        for n in data["nodes"]:
            if n["id"] == node_id:
                n["usage_count"] = n.get("usage_count", 0) + 1
                n["last_active"] = now.strftime("%Y-%m-%d %H:%M:%S")
                n["weight"] = self.base_weight
                n["status"] = "active"
                break
        self._save(data)
        return n

    def simulate_days(self, days, keep_active=None):
        """测试用：快进 days 天，让遗忘曲线实际生效"""
        now = datetime.now()
        future = now + timedelta(days=days)
        keep_active = keep_active or []
        data = self._load()
        for n in data["nodes"]:
            last = n.get("last_active") or n.get("created_at")
            if last:
                last_dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
                # 保持激活的节点按快进时间更新
                if n["id"] in keep_active:
                    n["last_active"] = future.strftime("%Y-%m-%d %H:%M:%S")
        self._save(data)
        return self.apply(now=future)


# ================= Demo =================
if __name__ == "__main__":
    # 在临时副本上演示，不污染主数据
    import shutil
    tmp = "demo_forget_test.json"
    shutil.copy("demo_cluster.json", tmp)

    fc = ForgettingCurve(tmp, half_life_days=30.0)

    print("=== 遗忘前：各节点权重 ===")
    data = fc._load()
    for n in data["nodes"]:
        print(f"  {n['name'][:18]:<20} weight={n['weight']}  usage={n.get('usage_count',0)}  last={n.get('last_active') or n.get('created_at')}")

    # 快进 60 天（约两个半衰期），直播簇节点刚被复习过保持活跃
    active_id = None
    for n in data["nodes"]:
        if n["name"] == "经常在直播间发弹幕":
            active_id = n["id"]
            break

    print(f"\n=== 快进 60 天（半衰期 30 天），仅 [{data and active_id}] 保持活跃 ===")
    report = fc.simulate_days(60, keep_active=[active_id] if active_id else [])

    print("\n--- 权重衰减的节点 ---")
    for name, old, new in report["decayed"]:
        print(f"  {name[:18]:<20} {old:.2f} -> {new:.3f}")

    print("\n--- 进入休眠的节点 ---")
    if report["dormant"]:
        for name in report["dormant"]:
            print(f"  {name[:18]:<20} (dormant)")
    else:
        print("  (无)")

    # 复习一个休眠节点
    print("\n=== 复习一个休眠节点：看它复活 ===")
    dormant_id = None
    data = fc._load()
    for n in data["nodes"]:
        if n.get("status") == "dormant":
            dormant_id = n["id"]
            break
    if dormant_id:
        fc.recall(dormant_id)
        data = fc._load()
        for n in data["nodes"]:
            if n["id"] == dormant_id:
                print(f"  {n['name'][:18]:<20} weight={n['weight']}  status={n['status']}  usage={n['usage_count']}")

    os.remove(tmp)
    print("(已清理临时副本，主数据文件未受影响)")
