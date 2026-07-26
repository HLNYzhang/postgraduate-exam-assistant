"""数据模型 - Pydantic 模型定义"""

from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class FileInfo(BaseModel):
    """上传文件信息"""
    file_id: str
    original_filename: str
    size: int
    content_type: str
    processed: bool = False
    upload_time: str = ""


class ErrorEntry(BaseModel):
    """错题条目"""
    id: str = ""
    question: str
    my_answer: str
    correct_answer: str
    chapter: str
    thought: str = ""
    created_at: str = ""


class ErrorResult(BaseModel):
    """AI 归因结果"""
    error_type: str
    confidence: float
    analysis: str
    advice: str
    weak_kps: List[str] = []
    related_kps: List[str] = []
    chapter: str
    urgency: str  # urgent / medium / low
    timestamp: str = ""


class ExerciseEntry(BaseModel):
    """习题条目"""
    id: str = ""
    stem: str
    options: List[dict] = []
    answer: str = ""
    type: str = "选择题"  # 选择题 / 简答题 / 填空题
    knowledge_points: List[str] = []
    difficulty: str = "中等"  # 基础 / 中等 / 难题
    chapter: str = ""


class ScoreRecord(BaseModel):
    """成绩记录"""
    week_label: str
    score: float
    date: str


class FuturePrediction(BaseModel):
    """未来预测"""
    label: str
    pred: float
    lower: float
    upper: float


class SuggestionItem(BaseModel):
    """学习建议"""
    priority: str  # high / medium / low
    icon: str
    title: str
    desc: str
    action: str


class DashboardData(BaseModel):
    """仪表盘数据"""
    score_history: List[ScoreRecord] = []
    predicted_score: float = 0
    mastery: dict = {}
    forgetting_curve: List[dict] = []
    alert_count: int = 0
    weak_chapters: List[str] = []
    future_scores: List[FuturePrediction] = []
    suggestions: List[SuggestionItem] = []
    total_knowledge_points: int = 0
    mastered_count: int = 0
    score_history_last: float = 0
    score_history_prev: float = 0


class LearningPathDay(BaseModel):
    """学习路径中的一天"""
    day: int
    chapter: str
    title: str
    activities: List[str] = []
    estimated_hours: float = 1
    is_weak: bool = False
    mastery_before: float = 0
    mastery_after: float = 0
    completed: bool = False


class LeaderboardEntry(BaseModel):
    """排行榜条目"""
    name: str
    avatar: str
    color: str
    hours: float
    errors_solved: int
    progress: float
    trend: str


class FeedEntry(BaseModel):
    """动态条目"""
    name: str
    avatar: str
    color: str
    activity: str
    time: str


class TeamEntry(BaseModel):
    """组队条目"""
    name: str
    members: int
    max_members: int
    desc: str


class SocialData(BaseModel):
    """社交数据"""
    leaderboard: List[LeaderboardEntry] = []
    feed: List[FeedEntry] = []
    teams: List[TeamEntry] = []
    my_rank: int = 1
    my_hours: float = 0
