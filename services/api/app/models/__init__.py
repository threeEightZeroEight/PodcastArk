"""ORM 模型注册入口（导入即注册到 Base.metadata）。"""
from services.api.app.models.claim import Claim, Stance
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment import Segment
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic

__all__ = [
    "Podcast",
    "Episode",
    "EpisodeStatus",
    "ProcessingJob",
    "JobType",
    "JobStatus",
    "Segment",
    "Topic",
    "SegmentTopic",
    "Claim",
    "Stance",
    "VectorEmbedding",
    "EmbeddingKind",
]