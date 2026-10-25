"""Segment 持久化仓储（幂等覆盖，OP-010）。

- 按 Episode「先删后插」实现确定性覆盖：`id = f"{episode_id}_seg{n}"`（实现文档 §7.2）。
- **不 commit**（与 `repository`/`jobs` 一致，事务由调用方 = Runner 控制）。
- 并发说明：正常流程下同一 Episode 仅有一个 TRANSCRIBE Job（链式创建一次），且同一 Job 不被重复领取；
  本函数**不提供额外锁**，极端并发（同一 episode 多个 job 同时写）为 last-writer-wins。
  由于「先删后插」在同一事务内完成，最终状态仍为「恰好一套分段」，但**不宣称完全并发安全**。
"""
from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import delete
from sqlalchemy.orm import Session

from services.api.app.models.segment import Segment


def replace_episode_segments(
    session: Session,
    *,
    episode_id: str,
    segments: Iterable,
    language: Optional[str] = None,
) -> int:
    """以确定性 `segment_id` 覆盖某 Episode 的全部分段（幂等）。

    `segments` 为鸭子类型的可迭代对象（需具 `start_ms/end_ms/text`，可选 `asr_confidence`），
    以**避免 api 层依赖 worker 层类型**。
    """
    session.execute(delete(Segment).where(Segment.episode_id == episode_id))
    count = 0
    for index, segment in enumerate(segments):
        session.add(
            Segment(
                id=f"{episode_id}_seg{index}",
                episode_id=episode_id,
                start_ms=segment.start_ms,
                end_ms=segment.end_ms,
                text=segment.text,
                language=language,
                asr_confidence=getattr(segment, "asr_confidence", None),
            )
        )
        count += 1
    session.flush()
    return count