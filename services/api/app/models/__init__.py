"""ORM 模型注册入口（导入即注册到 Base.metadata）。"""
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment import Segment

__all__ = [
    "Podcast",
    "Episode",
    "EpisodeStatus",
    "ProcessingJob",
    "JobType",
    "JobStatus",
    "Segment",
]