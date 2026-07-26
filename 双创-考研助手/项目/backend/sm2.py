"""
SM-2 间隔重复算法（SuperMemo 经典算法）

算法来源：https://www.supermemo.com/en/archives1990-2015/english/ol/sm2

SM-2 是 SuperMemo 的核心算法，也是 Anki 等主流间隔重复软件的基础。
在比赛中实现此算法是重要的技术创新加分项。

核心参数：
- quality: 回忆质量评分 (0-5)
  - 5: 完美回答
  - 4: 犹豫后正确
  - 3: 困难但回忆正确
  - 2: 错误，但答案看起来熟悉
  - 1: 错误，完全没印象
  - 0: 完全忘记

- repetitions: 连续正确次数
- ease_factor: 简易系数 (EF)，初始 2.5，最小 1.3
- interval: 当前复习间隔（天）
"""

import json
import os
import math
from datetime import datetime, date, timedelta
from typing import List, Optional, Dict, Any


def sm2(quality: int, repetitions: int = 0, ease_factor: float = 2.5,
        interval: int = 0) -> dict:
    """
    SM-2 算法核心计算

    Args:
        quality: 回忆质量 (0-5)
        repetitions: 连续正确次数
        ease_factor: 简易系数 (1.3-∞)
        interval: 当前间隔天数

    Returns:
        {
            "repetitions": 更新后的连续正确次数,
            "ease_factor": 更新后的简易系数,
            "interval": 新的复习间隔（天）,
            "next_review_date": 下次复习日期 (YYYY-MM-DD),
            "status": "learning" | "reviewing" | "relearning"
        }
    """
    quality = max(0, min(5, quality))

    if quality >= 3:
        # 回答正确
        if repetitions == 0:
            interval = 1
        elif repetitions == 1:
            interval = 6
        else:
            interval = round(interval * ease_factor)
        repetitions += 1
    else:
        # 回答错误 → 重置
        repetitions = 0
        interval = 1

    # 更新简易系数 (EF)
    # EF' = EF + (0.1 - (5-q) * (0.08 + (5-q) * 0.02))
    new_ef = ease_factor + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    ease_factor = max(1.3, new_ef)

    # 计算下次复习日期
    next_date = (date.today() + timedelta(days=interval)).isoformat()

    # 确定复习阶段
    if repetitions == 0:
        status = "relearning"
    elif repetitions <= 2:
        status = "learning"
    else:
        status = "reviewing"

    return {
        "repetitions": repetitions,
        "ease_factor": round(ease_factor, 2),
        "interval": interval,
        "next_review_date": next_date,
        "status": status,
    }


def calculate_retention(interval: int, ease_factor: float) -> float:
    """
    计算在给定间隔下的预测记忆保留率

    使用 SM-2 的遗忘曲线模型：
    R = e^(-interval / (ease_factor * 2.5))

    Args:
        interval: 距离上次复习的天数
        ease_factor: 简易系数

    Returns:
        预测保留率 (0-100)
    """
    if interval <= 0:
        return 100.0
    # 有效记忆强度 = ease_factor * 2.5（基准间隔）
    memory_strength = ease_factor * 2.5
    retention = math.exp(-interval / memory_strength) * 100
    return round(max(0, min(100, retention)), 1)


# ========== 复习项管理与持久化 ==========

class ReviewManager:
    """
    复习计划管理器

    管理所有复习项的 SM-2 状态，支持持久化到 JSON 文件。
    每个复习项是一个知识点的复习卡片。
    """

    def __init__(self, data_path: str = None):
        if data_path is None:
            data_path = os.path.join(os.path.dirname(__file__), "data", "reviews.json")
        self.data_path = data_path
        self._items: Dict[str, dict] = {}
        self._load()

    def _load(self):
        """从文件加载复习数据"""
        if os.path.exists(self.data_path):
            try:
                with open(self.data_path, "r", encoding="utf-8") as f:
                    self._items = json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                self._items = {}
        else:
            self._items = {}

    def _save(self):
        """保存复习数据到文件"""
        os.makedirs(os.path.dirname(self.data_path), exist_ok=True)
        with open(self.data_path, "w", encoding="utf-8") as f:
            json.dump(self._items, f, ensure_ascii=False, indent=2)

    def add_item(self, item_id: str, chapter: str, knowledge_point: str,
                 question: str = "", answer: str = "") -> dict:
        """添加新的复习项"""
        if item_id in self._items:
            return self._items[item_id]

        item = {
            "id": item_id,
            "chapter": chapter,
            "knowledge_point": knowledge_point,
            "question": question,
            "answer": answer,
            "repetitions": 0,
            "ease_factor": 2.5,
            "interval": 0,
            "last_review_date": None,
            "next_review_date": date.today().isoformat(),
            "review_history": [],
            "status": "new",
            "created_at": datetime.now().isoformat(),
        }
        self._items[item_id] = item
        self._save()
        return item

    def review_item(self, item_id: str, quality: int) -> Optional[dict]:
        """对某个复习项进行评分并更新 SM-2 参数"""
        if item_id not in self._items:
            return None

        item = self._items[item_id]
        result = sm2(
            quality=quality,
            repetitions=item["repetitions"],
            ease_factor=item["ease_factor"],
            interval=item["interval"],
        )

        # 更新项目参数
        item["repetitions"] = result["repetitions"]
        item["ease_factor"] = result["ease_factor"]
        item["interval"] = result["interval"]
        item["last_review_date"] = date.today().isoformat()
        item["next_review_date"] = result["next_review_date"]
        item["status"] = result["status"]

        # 记录复习历史
        item["review_history"].append({
            "date": date.today().isoformat(),
            "quality": quality,
            "interval": result["interval"],
            "ease_factor": result["ease_factor"],
        })

        # 保留最近 20 条历史
        if len(item["review_history"]) > 20:
            item["review_history"] = item["review_history"][-20:]

        self._save()
        return item

    def get_due_items(self, chapter: Optional[str] = None,
                      max_items: int = 20) -> List[dict]:
        """
        获取今日到期的复习项

        Args:
            chapter: 筛选科目，None 为全部
            max_items: 最大返回数量

        Returns:
            到期复习项列表（按紧急程度排序）
        """
        today = date.today().isoformat()
        due = []

        for item in self._items.values():
            if item["next_review_date"] and item["next_review_date"] <= today:
                if chapter and item["chapter"] != chapter:
                    continue
                # 计算预计保留率
                if item["last_review_date"]:
                    last = date.fromisoformat(item["last_review_date"])
                    days_since = (date.today() - last).days
                    retention = calculate_retention(days_since, item["ease_factor"])
                else:
                    retention = 100.0

                due.append({
                    **item,
                    "predicted_retention": retention,
                })

        # 按保留率升序（最危险的排最前）
        due.sort(key=lambda x: x["predicted_retention"])
        return due[:max_items]

    def get_due_count(self, chapter: Optional[str] = None) -> int:
        """获取到期复习项数量"""
        today = date.today().isoformat()
        return sum(
            1 for item in self._items.values()
            if item["next_review_date"] and item["next_review_date"] <= today
            and (chapter is None or item["chapter"] == chapter)
        )

    def get_stats(self) -> dict:
        """获取复习统计"""
        items = self._items.values()
        total = len(items)
        if total == 0:
            return {
                "total_items": 0,
                "due_today": 0,
                "reviewed_today": 0,
                "average_ease_factor": 2.5,
                "mastered": 0,
                "learning": 0,
            }

        today = date.today().isoformat()
        due_today = sum(1 for i in items if i["next_review_date"] and i["next_review_date"] <= today)
        reviewed_today = sum(1 for i in items if i.get("last_review_date") == today)
        avg_ef = sum(i["ease_factor"] for i in items) / total
        mastered = sum(1 for i in items if i["status"] == "reviewing")
        learning = sum(1 for i in items if i["status"] in ("learning", "new"))

        return {
            "total_items": total,
            "due_today": due_today,
            "reviewed_today": reviewed_today,
            "average_ease_factor": round(avg_ef, 2),
            "mastered": mastered,
            "learning": learning,
        }

    def get_all_items(self, chapter: Optional[str] = None) -> List[dict]:
        """获取所有复习项"""
        items = list(self._items.values())
        if chapter:
            items = [i for i in items if i["chapter"] == chapter]
        return items


# 全局单例
_manager: Optional[ReviewManager] = None


def get_manager() -> ReviewManager:
    """获取全局 ReviewManager 单例"""
    global _manager
    if _manager is None:
        _manager = ReviewManager()
    return _manager


def reset_manager():
    """重置管理器（主要用于测试）"""
    global _manager
    _manager = None
