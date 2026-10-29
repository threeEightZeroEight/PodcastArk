"""音频对象存储抽象与本地文件系统实现（OP-009）。

约定键（Q-05）：`audio/{podcast_id}/{episode_id}/original.<ext>`。
后续转写处理器按**同一约定键**定位已下载音频（见交付报告说明）。

本地实现：以 `root` 为根目录；写入采用**临时文件 + 原子替换**，任何失败都清理临时文件；
同一键重复写入**覆盖**（幂等）。暂不接 MinIO 或其他外部存储服务。
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Protocol, runtime_checkable


def _within_root(root, dest) -> bool:
    """目标路径规范化后是否仍位于音频根目录内（防路径穿越）。"""
    root_norm = os.path.normpath(os.path.abspath(str(root)))
    dest_norm = os.path.normpath(os.path.abspath(str(dest)))
    return dest_norm == root_norm or dest_norm.startswith(root_norm + os.sep)


def audio_key(podcast_id: str, episode_id: str, ext: str) -> str:
    """生成约定键 `audio/{podcast_id}/{episode_id}/original.<ext>`。"""
    suffix = ext if ext.startswith(".") else f".{ext}"
    return f"audio/{podcast_id}/{episode_id}/original{suffix}"


@dataclass(frozen=True, slots=True)
class StoredRef:
    """已存储对象的引用。"""

    key: str
    size_bytes: int


class MultipleAudioCandidatesError(RuntimeError):
    """同一 episode 目录下匹配到多个候选音频文件（**不做任意选择**）。"""


@runtime_checkable
class AudioStore(Protocol):
    def save(self, key: str, chunks: Iterable[bytes]) -> StoredRef:
        ...

    def exists(self, key: str) -> bool:
        ...

    def delete(self, key: str) -> None:
        ...

    def path_for(self, key: str) -> str:
        ...

    def resolve(self, podcast_id: str, episode_id: str) -> Optional[str]:
        ...


class LocalFilesystemAudioStore:
    """本地文件系统实现（根目录可配置；测试使用临时目录）。"""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)

    def path_for(self, key: str) -> str:
        return str(self.root / key)

    def resolve(self, podcast_id: str, episode_id: str) -> Optional[str]:
        """定位某 Episode 已下载的音频文件。

        - 目录不存在或无匹配 → 返回 `None`（明确的“缺失”结果）；
        - 恰好 1 个候选 → 返回其路径；
        - **多于 1 个候选 → 抛 `MultipleAudioCandidatesError`（绝不任意选择）**。
        排除写入中的临时文件（名含 `.part-`）。
        """
        directory = self.root / "audio" / podcast_id / episode_id
        if not directory.is_dir():
            return None
        candidates = sorted(
            path
            for path in directory.glob("original.*")
            if path.is_file() and ".part-" not in path.name
        )
        if not candidates:
            return None
        if len(candidates) > 1:
            raise MultipleAudioCandidatesError(
                f"匹配到多个候选音频：{[p.name for p in candidates]} "
                f"(podcast_id={podcast_id}, episode_id={episode_id})"
            )
        return str(candidates[0])

    def exists(self, key: str) -> bool:
        return (self.root / key).is_file()

    def delete(self, key: str) -> None:
        try:
            (self.root / key).unlink()
        except FileNotFoundError:
            pass

    def save(self, key: str, chunks: Iterable[bytes]) -> StoredRef:
        dest = self.root / key
        if not _within_root(self.root, dest):
            raise ValueError("路径越界：目标不在音频根目录内（拒绝写入）")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.part-{uuid.uuid4().hex}")
        size = 0
        try:
            with open(tmp, "wb") as handle:
                for chunk in chunks:
                    if not chunk:
                        continue
                    handle.write(chunk)
                    size += len(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            # 原子替换（同一文件系统内）
            os.replace(tmp, dest)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
        return StoredRef(key=key, size_bytes=size)