"""对**已处理 episode** 重新生成真实语义向量（BGE-M3）并原子重建 ES 索引（受控、可回滚）。

设计约束（与架构职责一致）：
- 复用已处理 episode 与其 segments，**不重跑下载/ASR**，不触碰其它 episode、不改授权状态。
- 覆盖该 episode 的 `vector_embeddings(SEGMENT)`：先删旧（规则式）向量再写 BGE-M3 向量，
  保证同一 episode 只有**一种语义空间**的向量（`model` 记录真实来源，禁止新旧混比）。
- `--rebuild-index`（默认开）：调用现有 `jobs.spark.index_builder.rebuild_indexes` 写**新版本**物理索引，
  校验通过后**单请求原子切换别名**；**不删除旧索引**（旧版本保留，可回滚）。
- Spark 聚类输入：重嵌入后 DB 中 SEGMENT 向量即为真实语义向量，Spark 读取同一张表，无需绕开职责边界。

依赖进程环境变量：`DATABASE_URL`、`ES_URL`（仅重建索引时需要）。

用法：
  python scripts/reembed_episode.py --episode ep_c9930a5f1fae674cde0072c13e2f4
  python scripts/reembed_episode.py --episode <id> --device cpu --no-rebuild-index
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select

from services.api.app.db.session import session_factory_from_env
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.segment import Segment
from services.worker.bge_embedder import BgeM3EmbeddingProvider
from services.worker.runner import WorkerRunner

DEFAULT_EPISODE = "ep_c9930a5f1fae674cde0072c13e2f4"


def _load_env_file(path: str = ".env") -> None:
    """把 `.env` 注入进程环境（仅 `setdefault`，**不打印任何值/密钥**）。"""
    file_path = Path(path)
    if not file_path.exists():
        return
    for line in file_path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _pack(vector) -> bytes:
    values = [float(v) for v in vector]
    return struct.pack(f"<{len(values)}f", *values)


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="reembed_episode", description=__doc__)
    parser.add_argument("--episode", default=DEFAULT_EPISODE, help="episode_id（默认已处理的 Real Python EP000）")
    parser.add_argument("--model", default="BAAI/bge-m3")
    parser.add_argument("--device", default="auto", help="auto|cuda|cpu")
    parser.add_argument("--cache-dir", default="data/models/embeddings")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--no-rebuild-index", dest="rebuild_index", action="store_false")
    parser.set_defaults(rebuild_index=True)
    return parser.parse_args(argv)


def _reembed(episode: str, model: str, device: str, cache_dir: str, batch_size: int) -> int:
    session_factory, _engine = session_factory_from_env(os.environ)
    with session_factory() as session:
        rows = (
            session.execute(
                select(Segment).where(Segment.episode_id == episode).order_by(Segment.id)
            )
            .scalars()
            .all()
        )
        if not rows:
            print(f"[reembed] 未找到该 episode 的 segments：{episode}", file=sys.stderr)
            return 2
        ids: List[str] = [row.id for row in rows]
        texts: List[str] = [row.text or "" for row in rows]

    provider = BgeM3EmbeddingProvider(
        model_name=model, device=device, cache_dir=cache_dir, batch_size=batch_size
    )
    started = time.time()
    vectors = provider.embed(texts)
    elapsed = time.time() - started
    dim = len(vectors[0]) if vectors else 0
    print(
        f"[reembed] segments={len(vectors)} dim={dim} model={provider.model} "
        f"device={provider.device} seconds={elapsed:.2f}"
    )
    if dim != 1024:
        print(f"[reembed] 维度异常：{dim} != 1024", file=sys.stderr)
        return 3

    with session_factory() as session:
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.SEGMENT,
                VectorEmbedding.ref_id.in_(ids),
            )
        )
        for segment_id, vector in zip(ids, vectors):
            session.add(
                VectorEmbedding(
                    id=f"SEGMENT_{segment_id}",
                    ref_id=segment_id,
                    kind=EmbeddingKind.SEGMENT,
                    dim=len(vector),
                    model=provider.model,
                    embedding=_pack(vector),
                )
            )
        session.commit()
    print(f"[reembed] 已覆盖写入 {len(ids)} 条 SEGMENT 向量（model={provider.model}）")
    return 0


def _rebuild_index(episode: str) -> int:
    es_url = (os.environ.get("ES_URL") or "http://127.0.0.1:9200").strip()
    if not es_url:
        print("[reembed] 未配置 ES_URL：跳过索引重建", file=sys.stderr)
        return 4

    session_factory, _engine = session_factory_from_env(os.environ)
    snapshot = WorkerRunner._load_index_snapshot(session_factory, episode)
    if snapshot is None:
        print("[reembed] 无法组装索引快照", file=sys.stderr)
        return 5

    from jobs.spark.index_builder import rebuild_indexes
    from services.worker.elasticsearch_index import ElasticsearchIndexClient

    vectors_present = sum(1 for seg in snapshot.segments if seg.vector)
    print(
        f"[reembed] 快照：segments={len(snapshot.segments)} 含向量={vectors_present} "
        f"topics={len(snapshot.topic_ids)}"
    )
    result = rebuild_indexes(ElasticsearchIndexClient(es_url), [snapshot])
    print(
        f"[reembed] 索引重建完成 version=v{result.version} "
        f"episode_docs={result.episode_docs} segment_docs={result.segment_docs} switched={result.switched}"
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    _load_env_file()
    args = _parse_args(argv)
    if not (os.environ.get("DATABASE_URL") or "").strip():
        print("[reembed] 未配置 DATABASE_URL", file=sys.stderr)
        return 1
    code = _reembed(args.episode, args.model, args.device, args.cache_dir, args.batch_size)
    if code != 0:
        return code
    if args.rebuild_index:
        return _rebuild_index(args.episode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())