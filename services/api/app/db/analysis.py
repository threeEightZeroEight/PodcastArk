"""Analyzer 结果持久化（幂等覆盖，OP-011 / OP-014 职责隔离）。

**职责边界（OP-014）**：Spark 全局主题聚类是 `topics` / `segment_topics` / TOPIC 向量的**权威来源**。
本模块**不再**创建、删除或覆盖这些全局主题数据；只持久化在线分析结果：
- `claims`：先删该 Episode 全部 segment 的旧记录，再插入（文档 §4.1）。
- `vector_embeddings`（**仅 `kind=SEGMENT`**）：按 `(ref_id, kind)` 先删后插，`id = f"{kind}_{ref_id}"`。
- `episodes.summary`：写入本次摘要。

**禁止**：写入/删除 `topics`、`segment_topics`、`kind=TOPIC` 向量（由 Spark 发布流程负责）。
`AnalysisResult.topics/segment_topics` 字段保留以兼容事件与 Fake Provider，但**不落库**。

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


def _pack(vector) -> bytes:
    values = list(vector)
    return struct.pack(f"<{len(values)}f", *values)


def persist_analysis(session: Session, *, episode_id: str, analysis) -> Dict[str, int]:
    """持久化在线分析结果（claims / SEGMENT 向量 / summary）；**不触碰全局主题表**。"""
    segment_ids = list(analysis.analyzed_segment_ids)

    # 1) 清理旧记录（仅 claims 与 SEGMENT 向量；不删 segment_topics / TOPIC 向量）
    if segment_ids:
        session.execute(delete(Claim).where(Claim.segment_id.in_(segment_ids)))
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.SEGMENT,
                VectorEmbedding.ref_id.in_(segment_ids),
            )
        )

    # 2) claims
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

    # 3) vector_embeddings：仅 SEGMENT（跳过 TOPIC，交给 Spark 发布流程）
    segment_embeddings = 0
    for embedding in analysis.embeddings:
        if embedding.kind != EmbeddingKind.SEGMENT.value:
            continue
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
        segment_embeddings += 1

    # 4) episodes.summary
    if analysis.summary is not None:
        episode = session.get(Episode, episode_id)
        if episode is not None:
            episode.summary = analysis.summary

    session.flush()
    return {
        "claims": len(analysis.claims),
        "segment_embeddings": segment_embeddings,
    }