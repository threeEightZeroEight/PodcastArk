"""Analyzer 结果持久化（幂等覆盖，OP-011）。

- 以**鸭子类型**消费 `AnalysisResult`（避免 api 层依赖 worker 类型）：需具
  `analyzed_segment_ids / topics / segment_topics / claims / embeddings / summary / chapters`。
- 幂等策略（重跑可安全覆盖）：
  - `claims` / `segment_topics`：先删该 Episode 全部 segment 的旧记录，再插入（文档 §4.1「重跑替换旧 claims」；
    schema 无软删列，故为同事务「先删后插」，与 `segments` 仓储一致）。
  - `vector_embeddings`：按 `(ref_id, kind)` 先删后插；`id = f"{kind}_{ref_id}"`。
  - `topics`：按 `id` upsert，并回填 `embedding_id = f"TOPIC_{topic_id}"`。
  - `episodes.summary`：写入本次摘要。
- **不 commit**（事务由调用方 = Runner 控制）。
- 向量以 float32 小端二进制落库（`struct.pack("<{n}f", *v)`，非 base64/JSON）。
"""
from __future__ import annotations

import struct
from typing import Dict

from sqlalchemy import delete
from sqlalchemy.orm import Session

from services.api.app.models.claim import Claim, Stance
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic


def _pack(vector) -> bytes:
    values = list(vector)
    return struct.pack(f"<{len(values)}f", *values)


def persist_analysis(session: Session, *, episode_id: str, analysis) -> Dict[str, int]:
    """以确定性覆盖写入某 Episode 的分析结果，返回各部分计数。"""
    segment_ids = list(analysis.analyzed_segment_ids)
    topic_ids = [t.id for t in analysis.topics]

    # 1) 清理旧记录（按 Episode 的 segment 与本次 topic 集合）
    if segment_ids:
        session.execute(delete(Claim).where(Claim.segment_id.in_(segment_ids)))
        session.execute(delete(SegmentTopic).where(SegmentTopic.segment_id.in_(segment_ids)))
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.SEGMENT,
                VectorEmbedding.ref_id.in_(segment_ids),
            )
        )
    if topic_ids:
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.TOPIC,
                VectorEmbedding.ref_id.in_(topic_ids),
            )
        )

    # 2) topics upsert + 回填 embedding_id
    for topic in analysis.topics:
        obj = session.get(Topic, topic.id)
        if obj is None:
            obj = Topic(
                id=topic.id,
                name=topic.name,
                slug=topic.slug,
                embedding_id=f"TOPIC_{topic.id}",
            )
            session.add(obj)
        else:
            obj.name = topic.name
            if topic.slug is not None:
                obj.slug = topic.slug
            obj.embedding_id = f"TOPIC_{topic.id}"

    # 3) segment_topics
    for assignment in analysis.segment_topics:
        session.add(
            SegmentTopic(
                segment_id=assignment.segment_id,
                topic_id=assignment.topic_id,
                score=assignment.score,
            )
        )

    # 4) claims
    for claim in analysis.claims:
        session.add(
            Claim(
                id=claim.id,
                segment_id=claim.segment_id,
                topic_id=claim.topic_id,
                stance=Stance(claim.stance) if claim.stance else None,
                claim_text=claim.claim_text,
                evidence_text=claim.evidence_text,
                confidence=claim.confidence,
                confidence_raw=claim.confidence_raw,
            )
        )

    # 5) vector_embeddings
    for embedding in analysis.embeddings:
        session.add(
            VectorEmbedding(
                id=f"{embedding.kind}_{embedding.ref_id}",
                ref_id=embedding.ref_id,
                kind=EmbeddingKind(embedding.kind),
                dim=len(embedding.vector),
                model=embedding.model,
                embedding=_pack(embedding.vector),
            )
        )

    # 6) episodes.summary
    if analysis.summary is not None:
        episode = session.get(Episode, episode_id)
        if episode is not None:
            episode.summary = analysis.summary

    session.flush()
    return {
        "topics": len(analysis.topics),
        "segment_topics": len(analysis.segment_topics),
        "claims": len(analysis.claims),
        "embeddings": len(analysis.embeddings),
    }