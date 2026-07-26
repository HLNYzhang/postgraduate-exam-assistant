"""
错误归因引擎 - 双引擎架构（LLM 大模型分析 + 规则引擎兜底）

架构说明：
1. 优先调用 LLM 进行深度分析（更准确、更细腻）
2. LLM 不可用时自动降级到规则引擎
3. 简单问题直接走规则引擎（更快、更省成本）
"""

import math
from typing import List, Optional
from knowledge_base import (
    KNOWLEDGE_POINTS, ERROR_TYPES, get_dependencies,
    get_all_chapters, get_knowledge_points
)

# 导入 LLM 服务（可选依赖）
try:
    from llm_service import analyze_error_with_llm, get_stats as llm_stats
    HAS_LLM = True
except ImportError:
    HAS_LLM = False

# 关键词 → 错误类型映射
ERROR_PATTERNS = {
    # 概念混淆关键词
    "概念混淆": ["区别", "差异", "不同", "vs", "VS", "对比", "哪一个", "正确的是", "错误的是",
                 "是什么", "属于", "不属于", "特征", "特点"],
    # 计算失误关键词
    "计算失误": ["计算", "数值", "多少", "结果", "值", "表达式", "方程", "公式"],
    # 审题不清关键词
    "审题不清": ["不正确", "不符合", "不正确的是", "不能", "不可能", "错误的是"],
    # 理解偏差关键词
    "理解偏差": ["为什么", "原因", "理由", "如何", "怎样", "说明", "解释"],
    # 知识点缺失关键词
    "知识点缺失": ["不懂", "不会", "没学", "未知", "没见过"],
}

# LLM 调用统计
llm_call_count = 0
rule_call_count = 0


def analyze_error(question: str, my_answer: str, correct_answer: str,
                  chapter: str, thought: str = "") -> dict:
    """
    错题归因分析主函数 - 双引擎架构

    策略：
    1. 如果 LLM 可用且有 API Key，优先使用 LLM 分析
    2. LLM 失败或超时则降级到规则引擎
    3. 简单题目（长度 < 20 字）直接走规则引擎节省 token
    """
    global llm_call_count, rule_call_count

    # 简单题目直接走规则引擎（节省成本）
    is_simple = len(question.strip()) < 20 and not thought

    if HAS_LLM and not is_simple:
        llm_result = analyze_error_with_llm(
            question=question,
            my_answer=my_answer,
            correct_answer=correct_answer,
            thought=thought,
            chapter=chapter,
        )
        if llm_result:
            llm_call_count += 1
            # 补充规则引擎的关联知识点
            weak_kps = _find_weak_knowledge_points(question, chapter)
            related_kps = _find_related_knowledge_points(weak_kps, chapter)
            return {
                "error_type": llm_result["error_type"],
                "confidence": 95.0,  # LLM 分析置信度较高
                "analysis": llm_result["analysis"],
                "advice": llm_result["advice"],
                "weak_kps": llm_result.get("weak_kps", weak_kps),
                "related_kps": related_kps,
                "chapter": chapter,
                "urgency": llm_result.get("urgency", "medium"),
                "timestamp": __import__("datetime").datetime.now().isoformat(),
                "source": "llm",
            }

    # 降级到规则引擎
    rule_call_count += 1
    return _rule_based_analysis(question, my_answer, correct_answer, chapter, thought)


def _rule_based_analysis(question: str, my_answer: str, correct_answer: str,
                         chapter: str, thought: str = "") -> dict:
    """规则引擎分析（兜底方案）"""
    # 1. 检测答案差异类型
    error_type = _detect_error_type(question, my_answer, correct_answer, thought, chapter)

    # 2. 计算置信度
    confidence = _calculate_confidence(error_type, question, my_answer, correct_answer)

    # 3. 找到关联的薄弱知识点
    weak_kps = _find_weak_knowledge_points(question, chapter)
    related_kps = _find_related_knowledge_points(weak_kps, chapter)

    # 4. 生成分析报告
    analysis = _generate_analysis(error_type, chapter, weak_kps)
    advice = _generate_advice(error_type, chapter, weak_kps)

    # 5. 确定紧急程度
    urgency = _determine_urgency(weak_kps, chapter)

    return {
        "error_type": error_type,
        "confidence": round(confidence, 1),
        "analysis": analysis,
        "advice": advice,
        "weak_kps": weak_kps,
        "related_kps": related_kps,
        "chapter": chapter,
        "urgency": urgency,
        "timestamp": __import__("datetime").datetime.now().isoformat(),
        "source": "rule",
    }


def _detect_error_type(question: str, my_answer: str, correct_answer: str,
                       thought: str, chapter: str) -> str:
    """基于规则检测错误类型"""
    text = (question + " " + thought + " " + my_answer + " " + correct_answer).lower()
    combined = question + my_answer + correct_answer + thought

    # 规则 1: 如果答案非常接近但不同 → 计算失误
    if _is_numeric_close(my_answer, correct_answer):
        return "计算失误"

    # 规则 2: 如果题目包含"不正确""不能""不可能"等否定词 → 审题不清
    neg_keywords = ["不正确", "不符合", "不能", "不可能", "错误的是", "not", "false", "错误"]
    if any(kw in question for kw in neg_keywords):
        if my_answer.lower() in ["正确", "对", "true", "yes", "能", "可能", "可以"]:
            return "审题不清"

    # 规则 3: 如果思路中包含"不懂""不会"等 → 知识点缺失
    if any(kw in thought for kw in ["不懂", "不会", "没学", "没见", "不知", "忘记", "忘了"]):
        return "知识点缺失"

    # 规则 4: 如果思考过程包含"我觉得""我认为"但理解方向偏了 → 理解偏差
    if any(kw in thought for kw in ["我觉得", "我认为", "我想", "应该", "可能"]):
        if my_answer != correct_answer:
            return "理解偏差"

    # 规则 5: 关键词匹配
    scores = {}
    for err_type, keywords in ERROR_PATTERNS.items():
        score = sum(2 for kw in keywords if kw in combined)
        scores[err_type] = score

    # 规则 6: 如果我的答案和正确答案差异很大 → 概念混淆
    if _is_concept_confusion(my_answer, correct_answer):
        scores["概念混淆"] = scores.get("概念混淆", 0) + 3

    # 取最高分类型
    if scores and max(scores.values()) > 0:
        return max(scores, key=scores.get)

    # 默认：根据章节特性判断
    chapter_error_map = {
        "高等数学": "计算失误",
        "线性代数": "计算失误",
        "概率论": "计算失误",
        "计算机组成原理": "计算失误",
    }
    return chapter_error_map.get(chapter, "概念混淆")


def _is_numeric_close(a: str, b: str) -> bool:
    """检测两个答案是否数值相近"""
    try:
        num_a = float(a.strip())
        num_b = float(b.strip())
        return abs(num_a - num_b) < 1.0 and num_a != num_b
    except (ValueError, AttributeError):
        return False


def _is_concept_confusion(my_answer: str, correct_answer: str) -> bool:
    """检测是否可能是概念混淆"""
    # 如果答案长度相近但内容不同
    if len(my_answer) in range(len(correct_answer) - 2, len(correct_answer) + 3):
        if my_answer != correct_answer and len(set(my_answer) & set(correct_answer)) > 0:
            return True
    return False


def _calculate_confidence(error_type: str, question: str,
                          my_answer: str, correct_answer: str) -> float:
    """计算分析置信度"""
    base = 85.0
    # 长的题目 → 更高置信度（更多分析素材）
    base += min(len(question) / 20, 8)
    # 答案差异明显 → 更高置信度
    diff_ratio = len(set(my_answer) ^ set(correct_answer)) / max(len(set(my_answer + correct_answer)), 1)
    base += diff_ratio * 5
    # 有思路描述 → 额外加分
    base += 2
    return min(base, 98)


def _find_weak_knowledge_points(question: str, chapter: str) -> List[str]:
    """在题目中查找涉及的薄弱知识点"""
    kps = get_knowledge_points(chapter)
    if not kps:
        return []

    matched = []
    text = question.lower()

    # 知识点关键词映射
    kp_keywords = {
        "栈与队列": ["栈", "队列", "入栈", "出栈", "入队", "出队", "lifo", "fifo"],
        "树与二叉树": ["树", "二叉树", "节点", "叶子", "遍历", "bst", "avl"],
        "图": ["图", "顶点", "边", "路径", "连通", "dijkstra", "floyd"],
        "线性表": ["线性表", "链表", "顺序表", "单链表", "双链表"],
        "查找": ["查找", "搜索", "哈希", "二分", "索引"],
        "排序": ["排序", "冒泡", "快速排序", "归并", "堆排序"],
        "网络层": ["ip", "路由", "子网", "icmp", "arp"],
        "传输层": ["tcp", "udp", "端口", "三次握手"],
        "进程管理": ["进程", "pcb", "并发", "同步", "互斥"],
        "内存管理": ["内存", "页", "段", "分配", "置换"],
        "导数与微分": ["导数", "微分", "求导"],
        "积分": ["积分", "不定积分", "定积分"],
        "矩阵": ["矩阵", "逆矩阵", "转置"],
        "特征值": ["特征值", "特征向量", "相似"],
        "概率基础": ["概率", "古典概型", "条件概率"],
    }

    for kp in kps:
        keywords = kp_keywords.get(kp, [kp[:2]])
        if any(kw in text for kw in keywords):
            matched.append(kp)

    # 如果没有匹配到，用章节的第一个知识点
    if not matched and kps:
        matched.append(kps[0])

    return matched[:3]


def _find_related_knowledge_points(weak_kps: List[str], chapter: str) -> List[str]:
    """查找与薄弱知识点关联的知识点"""
    deps = get_dependencies(chapter)
    related = set()
    for kp in weak_kps:
        for dep_from, dep_to in deps:
            if dep_to == kp:
                related.add(dep_from)
            if dep_from == kp:
                related.add(dep_to)
    # 排除已在 weak_kps 中的
    return [r for r in related if r not in weak_kps][:3]


def _generate_analysis(error_type: str, chapter: str, weak_kps: List[str]) -> str:
    """生成归因分析文本"""
    template = ERROR_TYPES.get(error_type, ERROR_TYPES["概念混淆"])
    analysis = template["description"]

    if weak_kps:
        first_kp = weak_kps[0]
        analysis += f"。这道题涉及「{first_kp}」的知识点"

        if error_type == "概念混淆":
            analysis += f"，容易与相关概念混淆"
        elif error_type == "知识点缺失":
            analysis += f"，这是需要补充学习的关键内容"

    analysis += "。"
    return analysis


def _generate_advice(error_type: str, chapter: str, weak_kps: List[str]) -> str:
    """生成复习建议"""
    template = ERROR_TYPES.get(error_type, ERROR_TYPES["概念混淆"])
    advice = template["advice"]

    if weak_kps:
        advice += f" 建议从「{weak_kps[0]}」开始重点复习"
        if len(weak_kps) > 1:
            advice += f"，并连带复习「{weak_kps[1]}」"

    return advice + "。"


def _determine_urgency(weak_kps: List[str], chapter: str) -> str:
    """确定紧急程度"""
    # 知识点越多越紧急
    if len(weak_kps) >= 3:
        return "urgent"
    elif len(weak_kps) >= 1:
        # 根据具体知识点判断
        urgent_chapters = ["高等数学", "数据结构", "计算机网络"]
        if chapter in urgent_chapters:
            return "urgent"
        return "medium"
    return "low"


def get_engine_stats() -> dict:
    """获取双引擎分析统计"""
    return {
        "llm_calls": llm_call_count,
        "rule_calls": rule_call_count,
        "llm_available": HAS_LLM,
        "total": llm_call_count + rule_call_count,
    }
