"""PodcastArk 契约层 Pydantic 模型。

唯一事实源之一：与 openapi.yaml、types.ts 严格对齐。
仅定义接口契约（事件 payload + REST 请求/响应），不包含 ORM 模型。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, Field, StringConstraints

# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------


class JobType(str, Enum):
    COLLECT = "COLLECT"
    DOWNLOAD = "DOWNLOAD"
    TRANSCRIBE = "TRANSCRIBE"
    ANALYZE = "ANALYZE"
    INDEX = "INDEX"
    PUBLISH_EVENT = "PUBLISH_EVENT"


class Stance(str, Enum):
    SUPPORT = "SUPPORT"
    OPPOSE = "OPPOSE"
    NEUTRAL = "NEUTRAL"
    MIXED = "MIXED"


class SearchMode(str, Enum):
    keyword = "keyword"
    semantic = "semantic"
    hybrid = "hybrid"


class InsufficientEvidenceReason(str, Enum):
    INSUFFICIENT_CLAIMS = "INSUFFICIENT_CLAIMS"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    NO_CITATIONS = "NO_CITATIONS"


class UserEventType(str, Enum):
    PLAY = "PLAY"
    PAUSE = "PAUSE"
    SEEK = "SEEK"
    COMPLETE = "COMPLETE"
    COLLECT = "COLLECT"
    LIKE = "LIKE"


class GraphNodeType(str, Enum):
    TOPIC = "TOPIC"
    PODCAST = "PODCAST"
    EPISODE = "EPISODE"
    SEGMENT = "SEGMENT"
    CLAIM = "CLAIM"


class GraphEdgeType(str, Enum):
    MENTIONS = "MENTIONS"
    RELATED_TO = "RELATED_TO"
    SUPPORTS = "SUPPORTS"
    OPPOSES = "OPPOSES"
    FROM_EPISODE = "FROM_EPISODE"


class RecommendationItemType(str, Enum):
    EPISODE = "EPISODE"
    SEGMENT = "SEGMENT"


# ---------------------------------------------------------------------------
# Kafka 事件（统一事件包外壳 + 轻量 payload）
# ---------------------------------------------------------------------------

T = TypeVar("T")


class BaseEvent(BaseModel, Generic[T]):
    """统一事件包外壳，payload 类型由具体事件约束。"""

    event_id: str
    event_type: str
    version: int = Field(default=1, ge=1)
    occurred_at: datetime
    payload: T


class EpisodeDiscoveredPayload(BaseModel):
    episode_id: str
    podcast_id: str
    guid: str
    title: str
    audio_url: str
    published_at: datetime
    duration_sec: Optional[int] = None


class EpisodeTranscribedPayload(BaseModel):
    episode_id: str
    language: str
    segment_count: int = Field(ge=0)
    transcript_path: str
    transcribe_ms: int = Field(ge=0)


class Chapter(BaseModel):
    title: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)


class SegmentAnalyzedPayload(BaseModel):
    episode_id: str
    analyzed_segment_ids: List[str]
    topic_ids: List[str]
    summary_ref: Optional[str] = None
    chapters: List[Chapter] = Field(default_factory=list)


class IndexUpdatedPayload(BaseModel):
    episode_id: str
    indexed_segments: int = Field(ge=0)
    index_name: str
    took_ms: int = Field(ge=0)


class JobFailedPayload(BaseModel):
    job_id: str
    episode_id: Optional[str] = None
    job_type: JobType
    error: str
    retry_count: int = Field(ge=0)
    stack_trace: Optional[str] = None


class UserEventPayload(BaseModel):
    user_id: str
    episode_id: Optional[str] = None
    segment_id: Optional[str] = None
    event_type: UserEventType
    position_ms: int = Field(ge=0)
    created_at: datetime


EpisodeDiscovered = BaseEvent[EpisodeDiscoveredPayload]
EpisodeTranscribed = BaseEvent[EpisodeTranscribedPayload]
SegmentAnalyzed = BaseEvent[SegmentAnalyzedPayload]
IndexUpdated = BaseEvent[IndexUpdatedPayload]
JobFailed = BaseEvent[JobFailedPayload]
UserEvent = BaseEvent[UserEventPayload]


# ---------------------------------------------------------------------------
# 搜索
# ---------------------------------------------------------------------------


class TopicRef(BaseModel):
    id: str
    name: str


class ScoreSet(BaseModel):
    bm25: Optional[float] = None
    vector: Optional[float] = None
    rrf: Optional[float] = None


class SearchHit(BaseModel):
    segment_id: str
    episode_id: str
    podcast_id: str
    episode_title: str
    podcast_title: str
    text: str
    highlight: str
    start_ms: int
    end_ms: int
    audio_url: str
    jump_url: str
    topics: List[TopicRef] = Field(default_factory=list)
    scores: ScoreSet
    reason: str


class EpisodeMetadataSearchHit(BaseModel):
    episode_id: str
    podcast_id: str
    title: str
    description: str
    author: Optional[str] = None
    category: Optional[str] = None
    published_at: Optional[str] = None
    duration_sec: Optional[int] = None
    audio_url: Optional[str] = None
    jump_url: str
    bm25_score: Optional[float] = None


class EpisodeMetadataSearchResponse(BaseModel):
    query: str
    mode: str = "metadata"
    total: int = Field(ge=0)
    total_is_exact: bool
    took_ms: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    has_next: bool
    items: List[EpisodeMetadataSearchHit] = Field(default_factory=list)


class SearchResponse(BaseModel):
    query: str
    mode: SearchMode
    took_ms: int = Field(ge=0)
    total: int = Field(ge=0)
    total_is_exact: bool
    result_window: Optional[int] = Field(default=None, ge=1)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    has_next: bool
    items: List[SearchHit] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 推荐
# ---------------------------------------------------------------------------


class SearchActivity(BaseModel):
    kind: Literal["search"]
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ListenActivity(BaseModel):
    kind: Literal["listen"]
    episode_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    position_ms: int = Field(strict=True, ge=0, le=2_147_483_647)


RecommendationActivity = Annotated[SearchActivity | ListenActivity, Field(discriminator="kind")]


class RecommendationHistoryRequest(BaseModel):
    activity: list[RecommendationActivity] = Field(max_length=16)
    interests: list[str] | None = Field(default=None, max_length=8)


class RecommendationItem(BaseModel):
    item_type: RecommendationItemType
    episode_id: Optional[str] = None
    segment_id: Optional[str] = None
    title: str
    cover_url: Optional[str] = None
    reason: str
    score: float
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    jump_url: Optional[str] = None


class RecommendationSection(BaseModel):
    type: str
    title: str
    items: List[RecommendationItem] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    sections: List[RecommendationSection] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 观点
# ---------------------------------------------------------------------------


class Claim(BaseModel):
    claim_id: str
    claim_text: str
    evidence_text: str
    stance: Stance
    confidence: float = Field(ge=0.0, le=1.0)
    segment_id: str
    episode_title: str
    start_ms: int
    end_ms: int
    jump_url: str


class StanceGroup(BaseModel):
    stance: Stance
    summary: str
    claims: List[Claim] = Field(default_factory=list)


class OpinionCandidateEvidence(BaseModel):
    claim_id: str
    claim_text: str
    evidence_text: str
    segment_id: str
    episode_id: str
    podcast_id: str
    episode_title: str = ""
    start_ms: int
    end_ms: int
    jump_url: str
    confidence: float = Field(ge=0.0, le=1.0)


class OpinionResponse(BaseModel):
    topic_id: str
    topic_name: str
    proposition: Optional[str] = None
    insufficient_evidence: bool
    insufficient_evidence_reason: Optional[InsufficientEvidenceReason] = None
    insufficient_evidence_detail: Optional[str] = None
    candidate_evidence: List[OpinionCandidateEvidence] = Field(default_factory=list)
    stances: List[StanceGroup] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 智能问答
# ---------------------------------------------------------------------------


class QARequest(BaseModel):
    question: str
    top_k: int = Field(default=8, ge=1)


class QACitation(BaseModel):
    segment_id: str
    episode_title: str
    start_ms: int
    end_ms: int
    jump_url: str


class QAResponse(BaseModel):
    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    insufficient_evidence: bool
    insufficient_evidence_reason: Optional[InsufficientEvidenceReason] = None
    citations: List[QACitation] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 知识图谱
# ---------------------------------------------------------------------------


class GraphNode(BaseModel):
    id: str
    start_ms: Optional[int] = Field(default=None, ge=0)
    label: str
    type: GraphNodeType
    score: Optional[float] = None
    jump_url: Optional[str] = None


class GraphEdge(BaseModel):
    source: str
    target: str
    type: GraphEdgeType
    weight: Optional[float] = None


class GraphData(BaseModel):
    nodes: List[GraphNode] = Field(default_factory=list)
    edges: List[GraphEdge] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 管理后台 / 实验
# ---------------------------------------------------------------------------


class AdminStats(BaseModel):
    podcasts: int = Field(ge=0)
    episodes: int = Field(ge=0)
    segments: int = Field(ge=0)
    audio_hours: float = Field(ge=0)
    indexed_segments: int = Field(ge=0)
    processing_jobs: dict[str, int] = Field(default_factory=dict)
    search_latency_p95_ms: Optional[float] = Field(default=None, ge=0)
    search_sample_count: int = Field(default=0, ge=0)
    search_latency_scope: str = "process_last_1000_successful_searches"
    search_backend_available: bool = False
    metadata_index_delay_sec: int = Field(ge=0)
    full_index_delay_sec: int = Field(ge=0)


class ExperimentSearchMode(BaseModel):
    mode: SearchMode
    recall_at_10: Optional[float] = None
    mrr: Optional[float] = None
    ndcg: Optional[float] = None
    latency_ms: Optional[int] = None


class ExperimentSearchResponse(BaseModel):
    experiment_id: str
    query: str
    modes: List[ExperimentSearchMode] = Field(default_factory=list)
