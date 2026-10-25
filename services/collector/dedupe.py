"""按 GUID 去重（幂等）。

去重规则：同一 `guid` 只保留首次出现，保持原顺序。
`dedupe_by_guid_across` 用于跨批次/跨轮次的幂等入库判断。
"""
from __future__ import annotations

from typing import Iterable

from services.collector.models import NormalizedEpisode


def dedupe_by_guid(episodes: Iterable[NormalizedEpisode]) -> list[NormalizedEpisode]:
    """保留每个 guid 的首次出现，维持输入顺序。"""
    seen: set[str] = set()
    result: list[NormalizedEpisode] = []
    for episode in episodes:
        if episode.guid in seen:
            continue
        seen.add(episode.guid)
        result.append(episode)
    return result


def dedupe_by_guid_across(
    seen: set[str], episodes: Iterable[NormalizedEpisode]
) -> list[NormalizedEpisode]:
    """跨批次幂等：把新见到的 guid 写入 `seen`，仅返回此前未见过的条目。"""
    fresh: list[NormalizedEpisode] = []
    for episode in episodes:
        if episode.guid in seen:
            continue
        seen.add(episode.guid)
        fresh.append(episode)
    return fresh