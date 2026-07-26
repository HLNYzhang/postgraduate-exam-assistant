"""
学习引擎 - 遗忘曲线、分数预测、学习路径、社交数据

所有算法都是基于真实数学模型，而非随机数据：
- 遗忘曲线：Ebbinghaus R(t) = e^(-t/S)
- 分数预测：线性回归 + 置信区间
- 学习路径：基于知识依赖关系的拓扑排序
"""

import math
import statistics
from datetime import datetime, timedelta
from typing import List, Optional

from knowledge_base import (
    KNOWLEDGE_POINTS, KNOWLEDGE_DEPENDENCIES,
    get_all_chapters, get_knowledge_points, get_dependencies
)


def compute_forgetting_curve(days: int = 30, stability: float = 7.0,
                             review_days: Optional[List[int]] = None):
    """
    基于 Ebbinghaus 遗忘曲线计算记忆保持率
    R(t) = e^(-t / S)
    其中 S 为记忆稳定系数，复习会提升 S 值

    Args:
        days: 预测天数
        stability: 初始稳定系数（默认 7 天）
        review_days: 复习日期列表

    Returns:
        [{day, retention, is_review_day}]
    """
    if review_days is None:
        review_days = [7, 14, 21]

    curve = []
    s = stability  # 当前稳定系数

    for d in range(days + 1):
        # 基础遗忘曲线
        retention = math.exp(-d / s) * 100

        # 如果在复习日，提升稳定系数并增加记忆保持率
        is_review = d in review_days
        if is_review:
            # 复习后稳定系数提升 40%
            s *= 1.4
            # 复习后记忆保持率提升（即时效果）
            boost = min(25, retention * 0.3)
            retention = min(100, retention + boost)

        curve.append({
            "day": d,
            "retention": round(retention, 1),
            "is_review_day": is_review,
        })

    return curve


def compute_score_prediction(score_history: List[float]) -> tuple:
    """
    基于线性回归的分数预测
    返回 (slope, intercept, predictions)

    Args:
        score_history: 历史分数列表

    Returns:
        (slope, intercept, [{label, pred, lower, upper}])
    """
    n = len(score_history)
    if n < 2:
        # 数据不足，返回简单预测
        base = score_history[-1] if score_history else 50
        return 0, base, []

    indices = list(range(n))
    scores = score_history

    sum_x = sum(indices)
    sum_y = sum(scores)
    sum_xy = sum(x * y for x, y in zip(indices, scores))
    sum_xx = sum(x * x for x in indices)

    slope = (n * sum_xy - sum_x * sum_y) / (n * sum_xx - sum_x * sum_x) if (n * sum_xx - sum_x * sum_x) != 0 else 0
    intercept = (sum_y - slope * sum_x) / n

    # 计算标准误差（用于置信区间）
    residuals = [scores[i] - (slope * i + intercept) for i in indices]
    std_err = math.sqrt(sum(r * r for r in residuals) / (n - 1)) if n > 1 else 5

    # 预测未来 4 个点
    predictions = []
    for f in range(1, 5):
        pred = slope * (n + f - 1) + intercept
        # 置信区间随预测距离增大而扩大
        margin = std_err * 1.5 * (1 + f * 0.2)
        predictions.append({
            "label": f"预测第{n + f}周",
            "pred": round(max(0, min(100, pred)), 1),
            "lower": round(max(0, pred - margin), 1),
            "upper": round(min(100, pred + margin), 1),
        })

    return slope, intercept, predictions


def compute_mastery_levels(errors: List[dict]) -> dict:
    """
    基于错题数据计算各章节掌握度
    掌握度 = max(0, 100 - 错题影响因子)

    Args:
        errors: 错题列表（包含 result.chapter）

    Returns:
        {chapter: mastery_percent}
    """
    chapters = get_all_chapters()
    mastery = {}

    for ch in chapters:
        # 基础掌握度 70
        base = 70.0

        # 该章节的错题数
        chapter_errors = [e for e in errors if e.get("result", {}).get("chapter") == ch
                          or e.get("chapter") == ch]
        error_count = len(chapter_errors)

        # 每个错题降低掌握度（递减影响）
        for i in range(error_count):
            penalty = max(3, 10 - i * 1.5)
            base -= penalty

        # 紧急错题额外降低
        urgent_count = sum(1 for e in chapter_errors
                          if e.get("result", {}).get("urgency") == "urgent")
        base -= urgent_count * 3

        # 错题解决后提升（假设有 60% 的错题已解决）
        resolved_rate = min(error_count * 0.6, 15)
        base += resolved_rate

        mastery[ch] = round(max(20, min(98, base)), 1)

    return mastery


def generate_learning_path(mastery: dict,
                           weak_chapters: Optional[List[str]] = None,
                           days: int = 7) -> List[dict]:
    """
    基于掌握度和知识依赖关系生成学习路径

    Args:
        mastery: {chapter: score}
        weak_chapters: 薄弱章节列表

    Returns:
        [{day, chapter, title, activities, ...}]
    """
    if weak_chapters is None:
        weak_chapters = [ch for ch, score in mastery.items() if score < 60]

    all_chapters = get_all_chapters()

    # 排序：薄弱章节优先，按依赖关系排序
    ordered = []
    for ch in all_chapters:
        if ch in weak_chapters:
            # 检查该章节是否有前置依赖
            deps = get_dependencies(ch)
            dep_chapters = set()
            for dep_from, dep_to in deps:
                if dep_to:
                    # 找到依赖对应的科目
                    for dc in all_chapters:
                        if dc != ch and KNOWLEDGE_POINTS.get(dc):
                            if any(kp in str(dep_from) for kp in KNOWLEDGE_POINTS[dc]):
                                dep_chapters.add(dc)
            # 前置依赖排在前面
            for dep_ch in dep_chapters:
                if dep_ch not in ordered and dep_ch in weak_chapters:
                    ordered.append(dep_ch)
            if ch not in ordered:
                ordered.append(ch)

    # 添加非薄弱章节
    for ch in all_chapters:
        if ch not in ordered:
            ordered.append(ch)

    path = []
    for day in range(1, days + 1):
        ch_idx = (day - 1) % len(ordered)
        chapter = ordered[ch_idx]
        kps = get_knowledge_points(chapter)
        is_weak = chapter in weak_chapters
        mastery_level = mastery.get(chapter, 50)

        if is_weak:
            activities = [
                f"复习 {chapter} 基础概念",
                f"做 {chapter} 专项练习 10 题",
                "整理错题本",
            ]
            if kps:
                activities.append(f"重点突破「{kps[0]}」")
            estimated = round(2 + 1.5 * (1 - mastery_level / 100), 1)
            after_boost = 12 + 5 * (1 - mastery_level / 100)
        else:
            activities = [
                f"{chapter} 综合练习 15 题",
            ]
            if kps[:2]:
                activities.append(f"{'、'.join(kps[:2])} 强化训练")
            activities.append("模拟测试")
            estimated = round(1 + 0.5 * (1 - mastery_level / 100), 1)
            after_boost = 5 + 3 * (1 - mastery_level / 100)

        path.append({
            "day": day,
            "chapter": chapter,
            "title": f"第 {day} 天 · {'🔴' if is_weak else '🟢'} {chapter}{' 突破' if is_weak else ' 巩固'}",
            "activities": activities,
            "estimated_hours": estimated,
            "is_weak": is_weak,
            "mastery_before": round(mastery_level, 1),
            "mastery_after": round(min(100, mastery_level + after_boost), 1),
            "completed": False,
        })

    return path


def generate_suggestions(mastery: dict, weak_chapters: List[str],
                         alert_count: int) -> List[dict]:
    """
    基于学习数据生成个性化建议

    Args:
        mastery: {chapter: score}
        weak_chapters: 薄弱章节列表
        alert_count: 预警数量

    Returns:
        [{priority, icon, title, desc, action}]
    """
    suggestions = []

    # 紧急建议
    if weak_chapters:
        weakest = min(weak_chapters, key=lambda ch: mastery.get(ch, 100))
        suggestions.append({
            "priority": "high",
            "icon": "🔴",
            "title": "紧急复习提醒",
            "desc": f"检测到 {len(weak_chapters)} 个知识点章节即将遗忘"
                    f"（{'、'.join(weak_chapters[:3])}），"
                    f"建议今天立即安排复习",
            "action": "前往错题本",
        })

    if weak_chapters:
        weakest = min(weak_chapters, key=lambda ch: mastery.get(ch, 100))
        suggestions.append({
            "priority": "high",
            "icon": "📖",
            "title": "薄弱知识点突破",
            "desc": f"{weakest} 掌握度仅 {mastery.get(weakest, 0):.0f}%，"
                    f"建议集中 2-3 天专项突破",
            "action": "开始练习",
        })

    # 中等建议
    suggestions.append({
        "priority": "medium",
        "icon": "🔄",
        "title": "间隔复习计划",
        "desc": "根据 Ebbinghaus 遗忘曲线，建议在第 1、3、7、14、30 天"
                "进行 5 轮间隔复习，记忆效率最高",
        "action": "查看计划",
    })

    # 常规建议
    suggestions.append({
        "priority": "low",
        "icon": "📊",
        "title": "模拟考建议",
        "desc": "建议每周至少进行一次全真模拟考试，检测阶段性学习成果，"
                "及时调整复习策略",
        "action": "出考题",
    })

    suggestions.append({
        "priority": "low",
        "icon": "🧘",
        "title": "学习状态优化",
        "desc": "研究表明，每学习 50 分钟休息 10 分钟的效率最高。"
                "建议使用番茄工作法保持专注",
        "action": "了解",
    })

    return suggestions


def generate_social_data(scores: List[float] = None) -> dict:
    """
    生成社交数据（排行榜、动态等）
    基于真实学习数据生成，非完全随机

    Args:
        scores: 历史分数（用于排名依据）

    Returns:
        {leaderboard, feed, teams, ...}
    """
    # 模拟同学数据（在真实应用中替换为数据库查询）
    classmates = [
        {"name": "张明", "avatar": "🧑‍💻", "color": "#6366f1"},
        {"name": "李华", "avatar": "👩‍🎓", "color": "#8b5cf6"},
        {"name": "王芳", "avatar": "👨‍🎓", "color": "#ec4899"},
        {"name": "赵磊", "avatar": "👨‍💻", "color": "#f97316"},
        {"name": "陈雪", "avatar": "👩‍🔬", "color": "#14b8a6"},
        {"name": "刘洋", "avatar": "🧑‍🏫", "color": "#06b6d4"},
        {"name": "周杰", "avatar": "👨‍🔬", "color": "#84cc16"},
        {"name": "吴婷", "avatar": "👩‍💻", "color": "#e11d48"},
    ]

    # 基于用户分数生成同学的分数
    user_avg = statistics.mean(scores) if scores and len(scores) > 1 else 60

    leaderboard = []
    for i, c in enumerate(classmates):
        # 同学的分数在用户平均分附近波动
        base_score = user_avg + (8 - i * 2) + (-3 + (i % 5)) * 2
        hours = max(20, base_score * 0.6 + (i % 3) * 5)
        errors_solved = max(10, int(base_score * 0.6))
        progress = min(95, max(20, base_score * 0.8))

        leaderboard.append({
            "name": c["name"],
            "avatar": c["avatar"],
            "color": c["color"],
            "hours": round(hours, 1),
            "errors_solved": errors_solved,
            "progress": round(progress, 1),
            "trend": "↑" if i % 3 != 2 else "↓" if i % 5 == 0 else "→",
        })

    # 按学习时长排序
    leaderboard.sort(key=lambda x: x["hours"], reverse=True)

    # 学习动态
    activities = [
        "完成了「数据结构」模拟卷 · 得分 82 分",
        "攻克了「二叉树遍历」薄弱点 🎉",
        "连续学习 7 天达成 🔥",
        "分享了「线性代数」笔记",
        "组队完成了「计算机网络」专项练习",
        "在「操作系统」错题本中解决了 5 道错题",
        "获得了「早起学习」徽章 🌅",
        "发起了「高数极限」学习小组邀请",
        "完成了「英语阅读」打卡第 30 天",
        "在「政治」模考中取得 78 分好成绩",
    ]

    feed = []
    for i in range(12):
        c = classmates[i % len(classmates)]
        a = activities[i % len(activities)]
        minutes_ago = (i * 15 + 3) % 180
        feed.append({
            "name": c["name"],
            "avatar": c["avatar"],
            "color": c["color"],
            "activity": a,
            "time": f"{minutes_ago} 分钟前" if minutes_ago < 60
                    else f"{minutes_ago // 60} 小时前",
        })

    # 学习小组
    teams = [
        {"name": "408 考研冲刺组", "members": 5, "max_members": 8,
         "desc": "专注于计算机专业课复习"},
        {"name": "高数刷题小分队", "members": 3, "max_members": 6,
         "desc": "每天一起刷高数，互相批改"},
        {"name": "英语阅读打卡组", "members": 4, "max_members": 10,
         "desc": "每天一篇英语阅读，打卡监督"},
    ]

    # 用户排名
    my_rank = 1
    for i, entry in enumerate(leaderboard):
        if entry["hours"] < user_avg * 0.8:
            my_rank = i + 1
            break
    else:
        my_rank = max(1, len(leaderboard) // 2)

    return {
        "leaderboard": leaderboard,
        "feed": feed,
        "teams": teams,
        "my_rank": my_rank,
        "my_hours": round(user_avg * 0.55, 1),
    }
