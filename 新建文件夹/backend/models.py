"""数据模型 - Pydantic 模型定义"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict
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
    urgency: str
    timestamp: str = ""


class ExerciseEntry(BaseModel):
    """习题条目"""
    id: str = ""
    stem: str
    options: List[dict] = []
    answer: str = ""
    type: str = "选择题"
    knowledge_points: List[str] = []
    difficulty: str = "中等"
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
    priority: str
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


# ========== 数据库升级新增模型 ==========

class UserAnswer(BaseModel):
    """用户答题（前端提交）"""
    question_id: int
    answer: str


class SubmitExamRequest(BaseModel):
    """提交试卷请求"""
    exam_id: int
    answers: List[UserAnswer]
    duration_seconds: Optional[int] = None


class AnswerDetail(BaseModel):
    """答题详情"""
    question_id: int
    q_number: int
    content: str
    options: Dict
    user_answer: str
    correct_answer: str
    is_correct: bool
    explanation: str
    knowledge_point: str
    score: int


class ExamResult(BaseModel):
    """提交试卷返回结果"""
    record_id: int
    score: int
    correct_count: int
    total_count: int
    accuracy_rate: float
    duration_seconds: Optional[int] = None
    submit_time: str
    details: List[AnswerDetail]
    weak_points: List[dict]


class ErrorBookItem(BaseModel):
    """错题本条目"""
    id: int
    question_id: int
    q_number: int
    content: str
    options: Dict
    correct_answer: str
    explanation: str
    knowledge_point: str
    year: str
    wrong_count: int
    last_wrong_time: str
    is_mastered: bool
    notes: Optional[str] = None


class HistoryRecord(BaseModel):
    """历史记录条目"""
    id: int
    score: int
    correct_count: int
    total_count: int
    accuracy: float
    duration_seconds: Optional[int] = None
    submit_time: str
    year: str
    title: str
    wrong_count: int


class UserRegister(BaseModel):
    """用户注册"""
    username: str
    password: str
    email: Optional[str] = None


class UserLogin(BaseModel):
    """用户登录"""
    username: str
    password: str


class UserInfo(BaseModel):
    """用户信息"""
    id: int
    username: str
    email: Optional[str] = None
    avatar: str = "😊"
    token: Optional[str] = None
