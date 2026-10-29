"""规则式 Analyzer 测试（真实算法；含真实语音转写文本的离线持久化验证）。"""
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.analysis import persist_analysis
from services.api.app.db.base import Base
from services.api.app.models.claim import Claim
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobType
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.api.app.models.topic_release import TopicActiveRelease, TopicRelease, TopicReleaseStatus
from services.worker import main as worker_main
from services.worker.analysis_types import SegmentSnapshot
from services.worker.analyze_processor import AnalyzerProcessor
from services.worker.processors import EpisodeSnapshot, ProcessorContext
from services.worker.rule_analyzers import (
    RuleClaimExtractor,
    RuleEmbeddingProvider,
    RuleSummaryProvider,
    RuleTopicProvider,
)

# 真实语音（Windows TTS）经 Whisper 转写得到的文本
REAL_TRANSCRIPT = (
    "Hello. This is a podcast arc transcription test. "
    "The quick brown fox jumps over the lazy dog. "
    "I think local transcription is good because it keeps audio private."
)


def _segments():
    return [
        SegmentSnapshot(id="ep1_seg0", episode_id="ep1", start_ms=0, end_ms=4000,
                        text="Hello. This is a podcast arc transcription test."),
        SegmentSnapshot(id="ep1_seg1", episode_id="ep1", start_ms=4000, end_ms=9000,
                        text="I think local transcription is good because it keeps audio private."),
    ]


def _processor():
    return AnalyzerProcessor(
        RuleEmbeddingProvider(), RuleTopicProvider(), RuleClaimExtractor(), RuleSummaryProvider()
    )


def _episode_snap():
    return EpisodeSnapshot(
        id="ep1", podcast_id="pod", guid="g1", audio_url=None,
        status=EpisodeStatus.TRANSCRIBED, title="T",
    )


# ---- embedding ----

def test_rule_embedding_is_deterministic_normalized_and_non_zero():
    provider = RuleEmbeddingProvider()
    first, second = provider.embed([REAL_TRANSCRIPT, REAL_TRANSCRIPT])
    assert first == second and len(first) == 1024
    assert any(value != 0.0 for value in first)
    norm = sum(value * value for value in first) ** 0.5
    assert abs(norm - 1.0) < 1e-6
    empty = provider.embed([""])[0]
    assert any(value != 0.0 for value in empty)  # 空文本也非零


# ---- claims（真实文本）----

def test_rule_claims_extract_stance_from_real_text():
    claims = RuleClaimExtractor().extract(_segments()[1], [])
    assert len(claims) >= 1
    claim = claims[0]
    assert "because" in claim.claim_text.lower()
    assert claim.stance == "SUPPORT"  # 含 "good"
    assert claim.confidence == 0.5 and claim.confidence_raw is None  # 规则评分，非概率
    assert claim.segment_id == "ep1_seg1"


def test_rule_claims_oppose_and_neutral():
    extractor = RuleClaimExtractor()
    oppose = extractor.extract(
        SegmentSnapshot(id="s1", episode_id="e", start_ms=0, end_ms=1,
                        text="I think this is a problem because it is wrong."), []
    )
    assert oppose and oppose[0].stance == "OPPOSE"
    neutral = extractor.extract(
        SegmentSnapshot(id="s2", episode_id="e", start_ms=0, end_ms=1,
                        text="We should consider the trade-offs."), []
    )
    assert neutral and neutral[0].stance == "NEUTRAL"


# ---- summary / topics ----

def test_rule_summary_is_extractive_and_chapters_grouped():
    outcome = RuleSummaryProvider().summarize("ep1", _segments(), [])
    assert outcome.summary and "podcast arc" in outcome.summary.lower()
    assert len(outcome.chapters) == 1
    assert outcome.chapters[0].start_ms == 0 and outcome.chapters[0].end_ms == 9000


def test_rule_topic_provider_is_empty_by_design():
    extraction = RuleTopicProvider().extract(_segments(), [[], []])
    assert extraction.topics == [] and extraction.assignments == []


# ---- Analyze 端到端（规则式）+ SQLite 持久化 ----

def test_analyzer_rule_pipeline_and_persistence():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf() as session:
        session.add(Podcast(id="pod", title="P", allowed_for_processing=True))
        session.add(Episode(id="ep1", podcast_id="pod", guid="g1", title="E", status=EpisodeStatus.TRANSCRIBED))
        session.commit()

    result = _processor().run(
        ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=_segments())
    )
    assert result.next_episode_status.value == "ANALYZING"
    assert result.next_job_type == JobType.INDEX
    assert result.analysis is not None
    assert result.analysis.claims and result.analysis.summary
    assert len(result.analysis.embeddings) == 2  # 仅 SEGMENT（主题由 Spark 负责）

    with sf() as session:
        persist_analysis(session, episode_id="ep1", analysis=result.analysis)
        session.commit()

    with sf() as session:
        assert session.scalar(select(func.count()).select_from(Claim)) >= 1
        assert session.scalar(select(func.count()).select_from(VectorEmbedding).where(
            VectorEmbedding.kind == EmbeddingKind.SEGMENT)) == 2
        assert session.scalar(select(func.count()).select_from(Topic)) == 0       # 不写全局主题
        assert session.scalar(select(func.count()).select_from(SegmentTopic)) == 0
        assert session.get(Episode, "ep1").summary  # 摘要已落库
    engine.dispose()


def test_build_analyzer_uses_rule_providers_not_fake():
    analyzer = worker_main._build_analyzer({"ANALYZE_ENABLED": "true"})
    assert analyzer is not None
    assert type(analyzer.embedding_provider).__name__ == "RuleEmbeddingProvider"
    assert type(analyzer.claim_extractor).__name__ == "RuleClaimExtractor"
    assert type(analyzer.summary_provider).__name__ == "RuleSummaryProvider"