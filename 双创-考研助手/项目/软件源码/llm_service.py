"""
LLM 统一调用服务 - 封装 DeepSeek/通义千问 API 调用

所有需要 AI 分析的功能统一通过此模块调用。
支持多 Provider 切换、降级策略、请求缓存。

API Key 配置方式（优先级从高到低）：
1. 环境变量 DEEPSEEK_API_KEY
2. 环境变量 LLM_API_KEY
3. .env 文件
"""

import json
import os
import time
import hashlib
from typing import Optional, Dict, Any, List
from datetime import datetime

import requests

# ========== 配置区 ==========

# 从环境变量读取 API Key
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
FALLBACK_API_KEY = os.environ.get("LLM_API_KEY", "")

# 默认使用 DeepSeek（性价比最高），可选 "deepseek" / "qwen"
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "deepseek")

# 各 Provider 配置
PROVIDER_CONFIG = {
    "deepseek": {
        "api_base": "https://api.deepseek.com",
        "model": "deepseek-v4-flash",
        "api_key": DEEPSEEK_API_KEY,
    },
    "qwen": {
        "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-turbo",
        "api_key": FALLBACK_API_KEY or DEEPSEEK_API_KEY,
    },
}

# 缓存配置（避免重复调用浪费 token）
_cache: Dict[str, Any] = {}
CACHE_TTL = 300  # 5 分钟缓存

# 请求统计
stats = {
    "total_requests": 0,
    "cache_hits": 0,
    "api_errors": 0,
    "last_error": None,
}


def _get_config() -> dict:
    """获取当前 Provider 配置"""
    config = PROVIDER_CONFIG.get(LLM_PROVIDER, PROVIDER_CONFIG["deepseek"])
    if not config["api_key"]:
        # 如果有备用 key 则自动切换
        for name, cfg in PROVIDER_CONFIG.items():
            if cfg["api_key"]:
                config = cfg
                break
    return config


def _cache_key(messages: list, model: str, temperature: float) -> str:
    """生成缓存键"""
    raw = json.dumps({"m": messages, "mod": model, "t": temperature}, ensure_ascii=False)
    return hashlib.md5(raw.encode()).hexdigest()


def _get_cached(key: str) -> Optional[Any]:
    """获取缓存"""
    if key in _cache:
        entry = _cache[key]
        if time.time() - entry["time"] < CACHE_TTL:
            stats["cache_hits"] += 1
            return entry["data"]
        else:
            del _cache[key]
    return None


def _set_cache(key: str, data: Any):
    """设置缓存"""
    _cache[key] = {"data": data, "time": time.time()}
    # 限制缓存大小
    if len(_cache) > 100:
        oldest = min(_cache.keys(), key=lambda k: _cache[k]["time"])
        del _cache[oldest]


def chat_completion(
    messages: List[dict],
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 2048,
    response_format: Optional[dict] = None,
    use_cache: bool = True,
    timeout: int = 30,
) -> Optional[dict]:
    """
    通用 LLM 调用接口

    Args:
        messages: 对话消息 [{"role": "user", "content": "..."}]
        model: 模型名，None 则用默认
        temperature: 温度 (0-1)
        max_tokens: 最大输出 token
        response_format: 如 {"type": "json_object"}
        use_cache: 是否使用缓存
        timeout: 超时秒数

    Returns:
        {"content": "...", "finish_reason": "stop", ...} 或 None（失败时）
    """
    config = _get_config()
    api_base = config["api_base"]
    api_key = config["api_key"]
    model_name = model or config["model"]

    if not api_key:
        stats["last_error"] = "未配置 API Key"
        return None

    # 缓存检查
    if use_cache:
        ck = _cache_key(messages, model_name, temperature)
        cached = _get_cached(ck)
        if cached is not None:
            return cached

    stats["total_requests"] += 1

    # 构建请求
    payload = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        payload["response_format"] = response_format

    try:
        resp = requests.post(
            f"{api_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )

        if resp.status_code != 200:
            stats["api_errors"] += 1
            stats["last_error"] = f"API {resp.status_code}: {resp.text[:200]}"
            return None

        result = resp.json()
        choice = result["choices"][0]
        output = {
            "content": choice["message"]["content"],
            "finish_reason": choice.get("finish_reason", "stop"),
            "model": model_name,
            "usage": result.get("usage", {}),
        }

        # 写入缓存
        if use_cache:
            _set_cache(ck, output)

        return output

    except requests.exceptions.Timeout:
        stats["api_errors"] += 1
        stats["last_error"] = f"API 超时 (>{timeout}s)"
        return None
    except Exception as e:
        stats["api_errors"] += 1
        stats["last_error"] = str(e)
        return None


def health_check() -> dict:
    """检查 LLM 服务状态"""
    config = _get_config()
    return {
        "provider": LLM_PROVIDER,
        "model": config.get("model", "unknown"),
        "configured": bool(config.get("api_key")),
        "stats": stats,
        "cache_size": len(_cache),
    }


# ========== 以下为各业务场景的专用 Prompt 模板 ==========


def analyze_error_with_llm(
    question: str,
    my_answer: str,
    correct_answer: str,
    thought: str = "",
    chapter: str = "",
) -> Optional[dict]:
    """
    使用 LLM 进行错题归因分析

    Returns:
        {"error_type", "analysis", "advice", "weak_knowledge_points", "urgency"} 或 None
    """
    prompt = f"""你是一位专业的考研辅导老师，精通考研各科目（数据结构、计算机网络、操作系统、计组、高数等）。
请分析学生的错题原因，输出 JSON 格式的分析结果。

## 题目
{question}

## 学生答案
{my_answer}

## 正确答案
{correct_answer}

## 学生的思路
{thought or "（未提供）"}

## 所属章节
{chapter or "（未指定）"}

请按以下 JSON 格式输出（不要加 markdown 代码块标记）：
{{
    "error_type": "概念混淆" | "计算失误" | "审题不清" | "理解偏差" | "知识点缺失",
    "analysis": "详细的错误原因分析（100-200字，具体指出哪里错了、为什么错）",
    "advice": "具体的复习建议（50-100字，可操作的建议）",
    "weak_knowledge_points": ["涉及的知识点1", "知识点2"],
    "urgency": "urgent" | "medium" | "low"
}}"""

    result = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.3,
        use_cache=True,
    )

    if result and result["content"]:
        try:
            parsed = json.loads(result["content"])
            return {
                "error_type": parsed.get("error_type", "概念混淆"),
                "analysis": parsed.get("analysis", ""),
                "advice": parsed.get("advice", ""),
                "weak_kps": parsed.get("weak_knowledge_points", []),
                "urgency": parsed.get("urgency", "medium"),
                "source": "llm",
            }
        except (json.JSONDecodeError, KeyError):
            pass

    return None


def generate_summary_with_llm(filename: str, chapter: str, kps: list) -> Optional[str]:
    """
    使用 LLM 生成文档摘要
    """
    import random
    kp_text = "、".join(kps[:8]) if kps else "基础知识"
    focus_areas = [
        "侧重核心概念和定义",
        "侧重知识体系和学习路径",
        "侧重重难点分析和易错点",
    ]
    focus = random.choice(focus_areas)
    prompt = f"""你是考研辅导老师，需要为一份考研学习资料生成摘要。

文件名：{filename}
所属科目：{chapter}
涵盖知识点：{kp_text}
侧重点：{focus}

请生成一份结构化的学习文档摘要，包括：
1. 核心知识点概述（列出最重要的 3-5 个知识点及简要说明）
2. 学习重点与难点
3. 复习建议（含建议用时）
4. 知识关联（各知识点之间的联系）

请用 Markdown 格式输出，语言简洁专业，适合考研学生阅读。"""

    result = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_tokens=1500,
        use_cache=False,
    )

    if result:
        return result["content"]
    return None


def generate_exam_with_llm(filename: str, chapter: str, kps: list) -> Optional[str]:
    """
    使用 LLM 生成考题（不缓存，每次生成不同的题目）
    """
    import random
    kp_text = "、".join(kps[:8]) if kps else "基础知识"
    # 加入随机种子让每次生成的题目不同
    variants = [
        "覆盖基础概念理解和综合应用分析",
        "侧重考察易混淆知识点和典型计算",
        "包含一道跨章节综合题",
    ]
    variant = random.choice(variants)
    prompt = f"""你是考研辅导老师，需要为以下内容生成 4 道模拟试题（每次生成不同的题目）。

科目：{chapter}
知识点：{kp_text}
出题风格：{variant}

要求：
1. 出 2 道选择题（每题 4 个选项）
2. 出 2 道简答题
3. 题目难度覆盖基础、中等
4. 题型贴近 408 考研真题风格
5. 每题附参考答案
6. 适合考研学生自测使用
7. 每次请出不同的题目，不要重复

请用 Markdown 格式输出。"""

    result = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.8,  # 提高温度增加多样性
        max_tokens=2500,
        use_cache=False,  # 禁用缓存，每次重新生成
    )

    if result:
        return result["content"]
    return None


def generate_mindmap_with_llm(chapter: str, kps: list, deps: list) -> Optional[str]:
    """
    使用 LLM 生成思维导图（Mermaid 格式 + 说明）
    """
    kp_text = "、".join(kps)
    deps_text = "；".join([f"「{d[0]}」→「{d[1]}」" for d in deps[:10]]) if deps else "（无明确依赖关系）"

    prompt = f"""你是考研辅导老师，需要为以下内容生成知识结构分析。

科目：{chapter}
知识点列表：{kp_text}
已知依赖关系：{deps_text}

请输出两部分：

第一部分：用 Mermaid 的 graph TD 格式画知识结构图
（只输出 mermaid 代码，不要 markdown 代码块标记）

第二部分：对知识结构的文字说明（100-150 字）
- 重点知识点
- 学习建议顺序
- 容易混淆的地方

两部分之间用 ===SPLIT=== 分隔。"""

    result = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.5,
        max_tokens=2000,
        use_cache=False,
    )

    if result:
        return result["content"]
    return None


def generate_weekly_report_with_llm(
    week_label: str,
    total_hours: float,
    completed_tasks: int,
    accuracy_trend: list,
    weak_areas: list,
) -> Optional[dict]:
    """
    使用 LLM 生成学习周报的 AI 评语
    """
    trend_text = " → ".join([f"{v}%" for v in accuracy_trend])
    prompt = f"""你是 AI 学习教练，为考研学生的周报生成个性化评语。

数据：
- 周次：{week_label}
- 总学习时长：{total_hours} 小时
- 完成任务数：{completed_tasks}
- 正确率趋势：{trend_text}
- 薄弱领域：{', '.join(weak_areas)}

请输出 JSON 格式（不要加 markdown 代码块标记）：
{{
    "ai_comment": "对学生本周表现的点评（50-80字，鼓励性语气）",
    "recommendation": "下周的学习建议（50-80字，具体可操作）",
    "improvement": "相比上周的进步描述（15字以内）"
}}"""

    result = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.6,
    )

    if result and result["content"]:
        try:
            return json.loads(result["content"])
        except json.JSONDecodeError:
            pass

    return None


def get_stats() -> dict:
    """获取 LLM 服务统计"""
    return dict(stats)


def reset_stats():
    """重置统计"""
    stats["total_requests"] = 0
    stats["cache_hits"] = 0
    stats["api_errors"] = 0
    stats["last_error"] = None
    _cache.clear()
