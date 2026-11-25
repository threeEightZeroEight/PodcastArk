"""PodcastArk 最小只读 API（OP-021）。

- 复用 `session_factory_from_env`（进程级 `DATABASE_URL`）；只读 `SELECT`。
- 端点：`/health`（迁移版本）、`/episodes`（列表，可按 `podcast_id` 过滤）、
  `/episodes/{episode_id}`（单集元数据）、`/episodes/{episode_id}/transcript`（转写段落）、
  `/episodes/{episode_id}/segments`（含当前有效 release 的 topic_ids）、
  `/search`（ES `segment_index` 别名）：`keyword`（BM25）、`semantic`（BGE-M3 + knn）、
  `hybrid`（keyword + semantic 的 RRF 融合）。
- **只读**：无写操作。
- 检索能力边界：`semantic|hybrid` 需**真实** embedding provider（`EMBEDDING_PROVIDER=bge-m3`）
  且索引内 `text_vector` 为同模型语义向量；未配置 → 501，不冒充。
"""
from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from itertools import combinations
from math import sqrt
from time import perf_counter
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from sqlalchemy import bindparam, text

from packages.contracts.models import (
    ListenActivity, RecommendationHistoryRequest, RecommendationResponse, SearchActivity,
)
from services.api.app.db.session import session_factory_from_env
from services.api.app.metrics import SearchMetrics
from services.api.app.recommendation import (
    history_recommendation_items, interest_reason, listening_vector, normalize_interests,
    recent_activities, recommendation_items,
)
from services.api.app.opinion_compare import (
    build_comparison, classify_relative_stance, select_evidence,
)
from services.collector.discovery import build_candidate, find_existing_podcast_id
from services.collector.feeds import FeedSpec
from services.collector.fetcher import HttpFeedFetcher
from services.collector.podcast_index import (
    PodcastIndexClient,
    PodcastIndexConfig,
    PodcastIndexConfigError,
    PodcastIndexError,
)
from services.collector.scheduler import collect_feeds
from services.worker.analyzers import AnalyzerError
from services.worker.bge_embedder import DEFAULT_MODEL
from services.worker.llm_provider import LLMError, provider_from_env
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS, SearchIndexError,
)
from services.worker.episode_search import (
    build_episode_search_params, parse_episode_search_response,
)
from services.worker.search_query import (
    SEARCH_CANDIDATE_LIMIT,
    build_knn_search_params,
    build_segment_search_params,
    group_by_episode,
    jump_url,
    parse_search_response,
    rrf_fuse,
)

app = FastAPI(title="PodcastArk API (minimal, read-only)")
SEARCH_METRICS = SearchMetrics()


@app.middleware("http")
async def measure_search(request: Request, call_next):
    started = perf_counter()
    response = await call_next(request)
    if request.url.path in ("/search", "/search/episodes") and response.status_code == 200:
        SEARCH_METRICS.observe((perf_counter() - started) * 1000)
    return response


def _open():
    return session_factory_from_env(os.environ)


def _open_search_client():
    """按 `ES_URL` 构造真实 ES 客户端；未配置 → 503（不静默回退 Fake）。"""
    url = (os.environ.get("ES_URL") or "").strip()
    if not url:
        raise HTTPException(status_code=503, detail="ES_URL 未配置：检索后端不可用")
    from services.worker.elasticsearch_index import ElasticsearchIndexClient

    return ElasticsearchIndexClient(url)


_QUERY_EMBEDDER = None


def _open_query_embedder():
    """按 `EMBEDDING_PROVIDER` 构造查询向量 provider（进程级缓存）；未配置 → 501。"""
    global _QUERY_EMBEDDER
    if _QUERY_EMBEDDER is not None:
        return _QUERY_EMBEDDER
    provider = (os.environ.get("EMBEDDING_PROVIDER") or "").strip().lower()
    if provider not in ("bge-m3", "bge_m3", "bge"):
        raise HTTPException(
            status_code=501,
            detail=(
                "semantic/hybrid 需要真实 embedding provider；"
                "当前未配置（需 EMBEDDING_PROVIDER=bge-m3）。不冒充语义检索。"
            ),
        )
    from services.worker.bge_embedder import BgeM3EmbeddingProvider

    _QUERY_EMBEDDER = BgeM3EmbeddingProvider(
        model_name=(os.environ.get("EMBEDDING_MODEL") or "BAAI/bge-m3").strip(),
        device=(os.environ.get("EMBEDDING_DEVICE") or "auto").strip(),
        cache_dir=(os.environ.get("EMBEDDING_CACHE_DIR") or "data/models/embeddings").strip(),
    )
    return _QUERY_EMBEDDER


@app.get("/health")
def health() -> Dict:
    try:
        session_factory, engine = _open()
    except Exception as exc:  # noqa: BLE001
        return {"status": "degraded", "db": f"unavailable: {type(exc).__name__}"}
    try:
        with session_factory() as session:
            version = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return {"status": "ok", "migration": version}
    finally:
        engine.dispose()


@app.get("/episodes")
def list_episodes(
    podcast_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict:
    """单集列表（分页）。返回 `total`（真实总数，便于前端翻页）。只读。"""
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            where = ""
            params: Dict[str, object] = {"limit": limit, "offset": offset}
            filters = []
            if podcast_id:
                filters.append("e.podcast_id = :p")
                params["p"] = podcast_id
            if status:
                filters.append("e.status = :s")
                params["s"] = status
            if filters:
                where = " WHERE " + " AND ".join(filters)
            total = session.execute(
                text("SELECT COUNT(*) FROM episodes e" + where),
                {k: v for k, v in params.items() if k in ("p", "s")},
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT e.id, e.podcast_id, e.title, e.status, e.duration_sec, "
                    "e.published_at, (e.summary IS NOT NULL) AS has_summary "
                    "FROM episodes e"
                    + where
                    + " ORDER BY e.published_at DESC, e.id LIMIT :limit OFFSET :offset"
                ),
                params,
            ).fetchall()
        return {
            "total": int(total or 0),
            "count": len(rows),
            "limit": limit,
            "offset": offset,
            "items": [dict(row._mapping) for row in rows],
        }
    finally:
        engine.dispose()


@app.get("/episodes/{episode_id}/segments")
def episode_segments(episode_id: str, limit: int = 50, offset: int = 0) -> Dict:
    """Return a stable page of segments with the active topic release."""
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            episode = session.execute(
                text("SELECT id FROM episodes WHERE id = :e"), {"e": episode_id}
            ).scalar()
            if episode is None:
                raise HTTPException(status_code=404, detail="episode 不存在")
            total = int(session.execute(
                text("SELECT COUNT(*) FROM segments WHERE episode_id = :e"),
                {"e": episode_id},
            ).scalar() or 0)
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id = 'current'")
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT s.id, s.start_ms, s.end_ms, s.text FROM segments s "
                    "WHERE s.episode_id = :e ORDER BY s.start_ms, s.id "
                    "LIMIT :limit OFFSET :offset"
                ),
                {"e": episode_id, "limit": limit, "offset": offset},
            ).fetchall()
            segment_ids = [row.id for row in rows]
            topic_map: Dict[str, List[str]] = {}
            if segment_ids and active:
                link_rows = session.execute(
                    text(
                        "SELECT segment_id, topic_id FROM segment_topics "
                        "WHERE release_id = :rel AND segment_id IN :ids"
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"rel": active, "ids": segment_ids},
                ).fetchall()
                for link in link_rows:
                    topic_map.setdefault(link[0], []).append(link[1])
        items: List[Dict] = []
        for row in rows:
            item = dict(row._mapping)
            item["topic_ids"] = topic_map.get(row.id, [])
            items.append(item)
        return {
            "count": len(items),
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_next": offset + len(items) < total,
            "active_release": active,
            "items": items,
        }
    finally:
        engine.dispose()


@app.get("/podcasts")
def list_podcasts(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)) -> Dict:
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            total = int(session.execute(text("SELECT COUNT(*) FROM podcasts")).scalar() or 0)
            rows = session.execute(text(
                "SELECT p.id, p.title AS name, COUNT(e.id) AS episode_count "
                "FROM podcasts p LEFT JOIN episodes e ON e.podcast_id = p.id "
                "GROUP BY p.id, p.title ORDER BY p.title, p.id LIMIT :limit OFFSET :offset"
            ), {"limit": limit, "offset": offset}).fetchall()
        return {"items": [dict(row._mapping) for row in rows], "total": total, "limit": limit, "offset": offset}
    finally:
        engine.dispose()


@app.get("/topics")
def list_topics(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)) -> Dict:
    """Browse the published release, prioritizing topics with multiple sources."""
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            release = session.execute(text("SELECT release_id FROM topic_active_release WHERE id='current'")).scalar()
            if not release:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "release_id": None}
            total = int(session.execute(text("SELECT COUNT(*) FROM topics WHERE release_id = :r"), {"r": release}).scalar() or 0)
            rows = session.execute(text(
                "WITH episode_counts AS ("
                " SELECT st.topic_id, s.episode_id, COUNT(*) AS segment_count "
                " FROM segment_topics st LEFT JOIN segments s ON s.id = st.segment_id "
                " WHERE st.release_id = :r GROUP BY st.topic_id, s.episode_id"
                ") SELECT t.id, t.name, COALESCE(SUM(ec.segment_count), 0) AS segment_count, "
                "COUNT(DISTINCT e.podcast_id) AS podcast_count "
                "FROM topics t LEFT JOIN episode_counts ec ON ec.topic_id = t.id "
                "LEFT JOIN episodes e ON e.id = ec.episode_id "
                "WHERE t.release_id = :r GROUP BY t.id, t.name "
                "ORDER BY podcast_count DESC, segment_count DESC, t.name, t.id LIMIT :limit OFFSET :offset"
            ), {"r": release, "limit": limit, "offset": offset}).fetchall()
        items = [{**row._mapping, "segment_count": int(row.segment_count)} for row in rows]
        return {"items": items, "total": total, "limit": limit, "offset": offset, "release_id": release}
    finally:
        engine.dispose()


@app.get("/topics/constellation")
def topic_constellation() -> Dict:
    """Show all published topics and their strongest shared-episode relationships."""
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            release = session.execute(text("SELECT release_id FROM topic_active_release WHERE id='current'")).scalar()
            if not release:
                return {"nodes": [], "edges": []}
            topics = session.execute(text(
                "SELECT id, name FROM topics WHERE release_id = :r ORDER BY id"
            ), {"r": release}).fetchall()
            rows = session.execute(text(
                "SELECT st.topic_id, s.episode_id, COUNT(*) AS segment_count "
                "FROM segment_topics st JOIN segments s ON s.id = st.segment_id "
                "WHERE st.release_id = :r GROUP BY st.topic_id, s.episode_id "
                "ORDER BY s.episode_id, st.topic_id"
            ), {"r": release}).fetchall()
    finally:
        engine.dispose()

    counts = dict.fromkeys((topic.id for topic in topics), 0)
    by_episode = defaultdict(list)
    for row in rows:
        if row.topic_id in counts:
            counts[row.topic_id] += row.segment_count
            by_episode[row.episode_id].append((row.topic_id, sqrt(row.segment_count)))

    # Cosine similarity of square-rooted episode counts reduces the effect of long episodes.
    overlap = defaultdict(float)
    for entries in by_episode.values():
        for (source, a), (target, b) in combinations(entries, 2):
            overlap[source, target] += a * b
    links = sorted(
        ((score / sqrt(counts[source] * counts[target]), source, target)
         for (source, target), score in overlap.items()),
        key=lambda link: (-link[0], link[1], link[2]),
    )
    best = {}
    parents = {topic_id: topic_id for topic_id in counts}
    neighbors = defaultdict(set)
    edges = []
    loops = []

    def root(topic_id):
        while parents[topic_id] != topic_id:
            topic_id = parents[topic_id]
        return topic_id

    def connect(weight, source, target):
        edges.append({"source": source, "target": target, "type": "RELATED_TO", "weight": min(weight, 1.0)})
        neighbors[source].add(target)
        neighbors[target].add(source)

    for weight, source, target in links:
        strongest = max(best.setdefault(source, weight), best.setdefault(target, weight))
        if weight < strongest * 0.65:
            continue
        a, b = root(source), root(target)
        if a == b:
            loops.append((weight, source, target))
        elif len(neighbors[source]) < 3 and len(neighbors[target]) < 3:
            parents[b] = a
            connect(weight, source, target)

    # Keep one longer loop per cluster, without turning dense groups into a web of triangles.
    closed = set()
    for weight, source, target in loops:
        cluster = root(source)
        if (cluster not in closed and len(neighbors[source]) < 3 and len(neighbors[target]) < 3
                and not neighbors[source].intersection(neighbors[target])):
            connect(weight, source, target)
            closed.add(cluster)
    return {
        "nodes": [{"id": topic.id, "label": topic.name, "type": "TOPIC", "score": counts[topic.id]} for topic in topics],
        "edges": edges,
    }


@app.get("/search/episodes")
def search_episodes(
    q: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    podcast_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> Dict:
    """Search titles/descriptions in episode_index, including pre-transcript entries.

    This endpoint does not use Whisper or the query embedding model. It only
    reports documents already present in episode_index.
    """
    query = (q or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="q 不能为空")
    if len(query) > 500:
        raise HTTPException(status_code=422, detail="q 最长 500 字符")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from 不得晚于 date_to")
    client = _open_search_client()
    try:
        response = client.search(
            EPISODE_INDEX_ALIAS,
            build_episode_search_params(
                query, page=page, size=page_size,
                podcast_id=podcast_id, date_from=date_from, date_to=date_to,
            ),
        )
    except SearchIndexError as exc:
        raise HTTPException(status_code=503, detail=f"元数据索引不可用：{exc}") from exc
    return parse_episode_search_response(
        response, query=query, page=page, size=page_size
    )

@app.get("/search")
def search(
    q: str,
    mode: Optional[str] = Query(None, pattern="^(keyword|semantic|hybrid)$"),
    top_k: int = 20,
    topic_ids: Optional[List[str]] = Query(None),
    podcast_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    page: int = 1,
    group_by: Optional[str] = Query(None, pattern="^(none|episode)$"),
) -> Dict:
    """片段检索：keyword（BM25）/ semantic（BGE-M3+knn）/ hybrid（RRF 融合）。

    `group_by=episode` 时额外返回按节目聚合的 `groups`（保留每组最相关片段、跳转时间与分数）。
    semantic/hybrid 在固定候选窗口内分页；`total` 为窗口内可浏览数量，
    `total_is_exact=false` 表明它不是全库匹配总数。索引更新期间不保证快照一致性。
    """
    query = (q or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="q 不能为空")
    effective = mode or "keyword"
    size = max(1, min(top_k, 100))
    page = max(1, page)
    offset = (page - 1) * size
    result_window = None if effective == "keyword" else SEARCH_CANDIDATE_LIMIT
    if result_window is not None and offset >= result_window:
        raise HTTPException(
            status_code=422,
            detail=f"{effective} 最多浏览前 {result_window} 条候选，请缩小检索范围",
        )
    client = _open_search_client()
    filters = dict(
        podcast_id=podcast_id, topic_ids=topic_ids, date_from=date_from, date_to=date_to
    )
    try:
        if effective == "keyword":
            resp = client.search(
                SEGMENT_INDEX_ALIAS,
                build_segment_search_params(query, size=size, page=page, **filters),
            )
            parsed = parse_search_response(resp, mode="keyword")
            items = parsed["items"]
            total = parsed["total"]
            took = parsed["took_ms"]
        else:
            vector = _open_query_embedder().embed_queries([query])[0]
            if effective == "semantic":
                parsed = parse_search_response(
                    client.search(
                        SEGMENT_INDEX_ALIAS,
                        build_knn_search_params(vector, size=SEARCH_CANDIDATE_LIMIT, **filters),
                    ),
                    mode="semantic",
                )
                candidates = parsed["items"][:SEARCH_CANDIDATE_LIMIT]
                total = len(candidates)
                items = candidates[offset : offset + size]
                took = parsed["took_ms"]
            else:  # hybrid：keyword 与 semantic 各取候选，应用侧 RRF 融合
                kw = parse_search_response(
                    client.search(
                        SEGMENT_INDEX_ALIAS,
                        build_segment_search_params(query, size=SEARCH_CANDIDATE_LIMIT, page=1, **filters),
                    ),
                    mode="keyword",
                )
                sm = parse_search_response(
                    client.search(
                        SEGMENT_INDEX_ALIAS,
                        build_knn_search_params(vector, size=SEARCH_CANDIDATE_LIMIT, **filters),
                    ),
                    mode="semantic",
                )
                fused = rrf_fuse(kw["items"], sm["items"])[:SEARCH_CANDIDATE_LIMIT]
                total = len(fused)
                items = fused[offset : offset + size]
                took = kw["took_ms"] + sm["took_ms"]
    except SearchIndexError as exc:
        raise HTTPException(status_code=503, detail=f"检索后端不可用：{exc}") from exc
    except AnalyzerError as exc:
        raise HTTPException(status_code=503, detail=f"embedding 不可用：{exc}") from exc
    payload = {
        "query": query,
        "mode": effective,
        "took_ms": took,
        "total": total,
        "total_is_exact": effective == "keyword",
        "result_window": result_window,
        "page": page,
        "page_size": size,
        "has_next": page * size < total,
        "items": items,
    }
    if group_by == "episode":
        payload["groups"] = group_by_episode(items)
    return payload

def _iso(value) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


@app.get("/episodes/{episode_id}")
def get_episode(episode_id: str) -> Dict:
    """单集元数据（对齐 `openapi.yaml` `Episode`）。不存在 → 404。只读。"""
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            row = session.execute(
                text(
                    "SELECT e.id, e.podcast_id, e.title, e.description, e.audio_url, "
                    "e.duration_sec, e.published_at, e.status, "
                    "p.title AS podcast_title, COALESCE(e.image_url, p.image_url) AS cover_url "
                    "FROM episodes e LEFT JOIN podcasts p ON p.id = e.podcast_id "
                    "WHERE e.id = :e"
                ),
                {"e": episode_id},
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="episode 不存在")
        return {
            "episode_id": row.id,
            "podcast_id": row.podcast_id,
            "title": row.title,
            "description": row.description,
            "audio_url": row.audio_url,
            "duration_sec": row.duration_sec,
            "published_at": _iso(row.published_at),
            "status": row.status,
            "podcast_title": row.podcast_title,
            "cover_url": row.cover_url,
        }
    finally:
        engine.dispose()


@app.get("/episodes/{episode_id}/transcript")
def episode_transcript(
    episode_id: str, limit: int = 500, offset: int = 0,
    around_ms: Optional[int] = Query(None, ge=0, le=9223372036854775807),
) -> Dict:
    """Return ordered transcript pages; older callers keep using segments."""
    limit = max(1, min(limit, 5000))
    offset = max(0, offset)
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            exists = session.execute(
                text("SELECT id FROM episodes WHERE id = :e"), {"e": episode_id}
            ).scalar()
            if exists is None:
                raise HTTPException(status_code=404, detail="episode 不存在")
            total = int(session.execute(
                text("SELECT COUNT(*) FROM segments WHERE episode_id = :e"),
                {"e": episode_id},
            ).scalar() or 0)
            if around_ms is not None:
                preceding = int(session.execute(
                    text("SELECT COUNT(*) FROM segments WHERE episode_id = :e AND start_ms <= :t"),
                    {"e": episode_id, "t": around_ms},
                ).scalar() or 0)
                offset = max(0, preceding - 1) // limit * limit
            rows = session.execute(
                text(
                    "SELECT id, start_ms, end_ms, text FROM segments "
                    "WHERE episode_id = :e ORDER BY start_ms, id "
                    "LIMIT :limit OFFSET :offset"
                ),
                {"e": episode_id, "limit": limit, "offset": offset},
            ).fetchall()
        return {
            "episode_id": episode_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_next": offset + len(rows) < total,
            "segments": [
                {
                    "segment_id": row.id,
                    "start_ms": row.start_ms,
                    "end_ms": row.end_ms,
                    "text": row.text,
                }
                for row in rows
            ],
        }
    finally:
        engine.dispose()


_PAGE_SIZE = 50


@app.get("/admin/jobs")
def admin_jobs(
    status: Optional[str] = Query(
        None, pattern="^(PENDING|RUNNING|SUCCESS|FAILED|RETRYING)$"
    ),
    page: int = 1,
) -> Dict:
    """任务列表（对齐 `openapi.yaml` `JobListResponse`）。可选按 `status` 过滤。只读。"""
    page = max(1, page)
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            where = ""
            params: Dict[str, object] = {}
            if status:
                where = " WHERE status = :s"
                params["s"] = status
            total = session.execute(
                text("SELECT COUNT(*) FROM processing_jobs" + where), params
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT id, episode_id, job_type, status, retry_count, error, "
                    "started_at, finished_at FROM processing_jobs"
                    + where
                    + " ORDER BY id LIMIT :limit OFFSET :offset"
                ),
                {**params, "limit": _PAGE_SIZE, "offset": (page - 1) * _PAGE_SIZE},
            ).fetchall()
        items = [
            {
                "job_id": row.id,
                "episode_id": row.episode_id,
                "job_type": row.job_type,
                "status": row.status,
                "retry_count": row.retry_count,
                "error": row.error,
                "started_at": _iso(row.started_at),
                "finished_at": _iso(row.finished_at),
            }
            for row in rows
        ]
        return {"total": int(total or 0), "page": page, "page_size": _PAGE_SIZE,
                "has_next": (page - 1) * _PAGE_SIZE + len(items) < int(total or 0), "items": items}
    finally:
        engine.dispose()

@app.get("/admin/stats")
def admin_stats() -> Dict:
    """数据中心统计（对齐 `openapi.yaml` `AdminStats`）。只读。

    - `indexed_segments`：优先取 ES `segment_index` 真实计数（ES 不可用则 0）。
    - `metadata_index_delay_sec` / `full_index_delay_sec`：真实计算 `avg(indexed_at - created_at)`
      （规格 §R1：元数据/片段两阶段索引）。
    - `search_latency_p95_ms`：本进程最近 1000 次成功搜索的处理时间，含 query embedding；
      不含网络传输，无样本时 null，进程重启后重置。
    """
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            counts = session.execute(
                text(
                    "SELECT "
                    "(SELECT COUNT(*) FROM podcasts) AS podcasts, "
                    "(SELECT COUNT(*) FROM episodes) AS episodes, "
                    "(SELECT COUNT(*) FROM segments) AS segments, "
                    "(SELECT COALESCE(SUM(duration_sec), 0) FROM episodes) AS total_duration"
                )
            ).fetchone()
            job_rows = session.execute(
                text("SELECT status, COUNT(*) AS c FROM processing_jobs GROUP BY status")
            ).fetchall()
            delay_rows = session.execute(
                text(
                    "SELECT created_at, metadata_indexed_at, full_indexed_at FROM episodes "
                    "WHERE metadata_indexed_at IS NOT NULL"
                )
            ).fetchall()
    finally:
        engine.dispose()

    jobs = {row.status: int(row.c) for row in job_rows}
    indexed = 0
    search_available = False
    es_url = (os.environ.get("ES_URL") or "").strip()
    if es_url:
        from services.worker.elasticsearch_index import ElasticsearchIndexClient

        try:
            indexed = int(ElasticsearchIndexClient(es_url).documents_count(SEGMENT_INDEX_ALIAS))
            search_available = True
        except Exception:  # noqa: BLE001 - ES 不可用时不计入，不冒充
            indexed = 0
    meta_delays: List[float] = []
    full_delays: List[float] = []
    for row in delay_rows:
        created = _parse_dt(row.created_at)
        meta = _parse_dt(row.metadata_indexed_at)
        full = _parse_dt(row.full_indexed_at)
        if created is not None and meta is not None:
            meta_delays.append(max(0.0, (meta - created).total_seconds()))
        if created is not None and full is not None:
            full_delays.append(max(0.0, (full - created).total_seconds()))
    return {
        "podcasts": int(counts.podcasts),
        "episodes": int(counts.episodes),
        "segments": int(counts.segments),
        "audio_hours": round(int(counts.total_duration) / 3600.0, 2),
        "indexed_segments": indexed,
        "processing_jobs": jobs,
        **SEARCH_METRICS.snapshot(),
        "search_backend_available": search_available,
        "metadata_index_delay_sec": int(sum(meta_delays) / len(meta_delays)) if meta_delays else 0,
        "full_index_delay_sec": int(sum(full_delays) / len(full_delays)) if full_delays else 0,
    }

@app.post("/admin/jobs/{job_id}/retry")
def admin_retry_job(job_id: str) -> Dict:
    """重试单个**失败**任务：`FAILED → PENDING`（对齐 `openapi.yaml` `JobRetryResponse`）。

    仅允许 `FAILED`（其他状态 409，不存在 404），重置 `retry_count`/`error`/时间戳。
    这是本项目唯一的**写**端点，范围严格限定为单个 job 状态复位。
    """
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            row = session.execute(
                text("SELECT status FROM processing_jobs WHERE id = :j"), {"j": job_id}
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="job 不存在")
            if row.status != "FAILED":
                raise HTTPException(
                    status_code=409, detail=f"仅 FAILED 可重试，当前状态={row.status}"
                )
            session.execute(
                text(
                    "UPDATE processing_jobs SET status = 'PENDING', retry_count = 0, "
                    "error = NULL, started_at = NULL, finished_at = NULL WHERE id = :j"
                ),
                {"j": job_id},
            )
            session.commit()
        return {"job_id": job_id, "status": "PENDING"}
    finally:
        engine.dispose()

_STANCE_ORDER = ["SUPPORT", "OPPOSE", "NEUTRAL", "MIXED"]


def _summarize_stance(llm, stance: str, claims: List[Dict]) -> str:
    """规格 §7.4：按 stance 分组后由 **LLM** 生成 summary；无 LLM/失败 → 规则式回退（不伪造）。"""
    fallback = f"{len(claims)} 条主张（规则式抽取）"
    if llm is None:
        return fallback
    texts = "\n".join(f"- {claim['claim_text']}" for claim in claims[:10])
    prompt = f"观点立场为 {stance}。请用中文一句话概括以下主张的共同要点：\n{texts}"
    try:
        out = llm.chat([{"role": "user", "content": prompt}], max_tokens=120).strip()
    except LLMError:
        return fallback
    return out or fallback


def _topic_opinions_for_proposition(topic_id: str, proposition: str) -> Dict:
    """Retrieval-grounded, proposition-relative comparison across podcasts."""
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            topic = session.execute(
                text("SELECT id, name FROM topics WHERE id = :t"),
                {"t": topic_id},
            ).fetchone()
            if topic is None:
                raise HTTPException(status_code=404, detail="topic 不存在")
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id='current'")
            ).scalar()
        if not active:
            return build_comparison(
                topic_id, topic.name, proposition, [], {}, llm_available=False
            )

        query_vector = _open_query_embedder().embed_queries([proposition])[0]
        client = _open_search_client()
        try:
            result = parse_search_response(
                client.search(
                    SEGMENT_INDEX_ALIAS,
                    build_knn_search_params(
                        query_vector, size=100, topic_ids=[topic_id]
                    ),
                ),
                mode="semantic",
            )
        except SearchIndexError as exc:
            raise HTTPException(status_code=503, detail=f"观点检索后端不可用：{exc}") from exc
        except AnalyzerError as exc:
            raise HTTPException(status_code=503, detail=f"观点向量不可用：{exc}") from exc

        segment_ids = list(dict.fromkeys(
            item["segment_id"] for item in result["items"]
            if item.get("segment_id")
        ))
        if not segment_ids:
            return build_comparison(
                topic_id, topic.name, proposition, [], {}, llm_available=False
            )
        with session_factory() as session:
            rows = session.execute(
                text(
                    "SELECT c.id AS claim_id, c.segment_id, s.episode_id, "
                    "e.podcast_id, c.claim_text, c.evidence_text, c.confidence, "
                    "s.text AS transcript, s.start_ms, s.end_ms, "
                    "e.title AS episode_title "
                    "FROM claims c JOIN segments s ON s.id = c.segment_id "
                    "JOIN episodes e ON e.id = s.episode_id "
                    "JOIN segment_topics st ON st.segment_id = s.id "
                    "WHERE st.topic_id = :t AND st.release_id = :rel "
                    "AND c.segment_id IN :ids "
                    "ORDER BY c.confidence DESC, c.id LIMIT 500"
                ).bindparams(bindparam("ids", expanding=True)),
                {"t": topic_id, "rel": active, "ids": segment_ids},
            ).fetchall()

        candidates = select_evidence(
            [dict(row._mapping) for row in rows], segment_ids
        )
        llm = _open_llm()
        classifications = classify_relative_stance(llm, proposition, candidates)
        return build_comparison(
            topic_id, topic.name, proposition, candidates, classifications,
            llm_available=llm is not None,
        )
    finally:
        engine.dispose()


@app.get("/topics/{topic_id}/opinions")
def topic_opinions(
    topic_id: str, proposition: Optional[str] = Query(None, max_length=300)
) -> Dict:
    if proposition is not None:
        cleaned = proposition.strip()
        if len(cleaned) < 5:
            raise HTTPException(status_code=422, detail="proposition 至少需要 5 个字符")
        return _topic_opinions_for_proposition(topic_id, cleaned)
    """主题观点对比（对齐 `openapi.yaml` `OpinionResponse`）。

    数据来源：`claims`（Analyzer **规则式**抽取，能力边界见 `rule_analyzers`），按 `stance`
    分组（顺序 SUPPORT/OPPOSE/NEUTRAL/MIXED）。无 claims → `insufficient_evidence=true`
    且 `reason=INSUFFICIENT_CLAIMS`。主题不存在 → 404。只读。
    """
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            topic = session.execute(
                text("SELECT id, name FROM topics WHERE id = :t"), {"t": topic_id}
            ).fetchone()
            if topic is None:
                raise HTTPException(status_code=404, detail="topic 不存在")
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id = 'current'")
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT c.id, c.segment_id, s.episode_id, c.stance, c.claim_text, "
                    "c.evidence_text, c.confidence, s.start_ms, s.end_ms, e.title AS episode_title "
                    "FROM segment_topics st "
                    "JOIN segments s ON s.id = st.segment_id "
                    "JOIN claims c ON c.segment_id = s.id "
                    "JOIN episodes e ON e.id = s.episode_id "
                    "WHERE st.topic_id = :t AND st.release_id = :rel ORDER BY c.confidence DESC"
                ),
                {"t": topic_id, "rel": active},
            ).fetchall()
    finally:
        engine.dispose()

    grouped: Dict[str, List[Dict]] = {}
    for row in rows:
        stance = row.stance or "NEUTRAL"
        grouped.setdefault(stance, []).append(
            {
                "claim_id": row.id,
                "claim_text": row.claim_text,
                "evidence_text": row.evidence_text,
                "stance": stance,
                "confidence": float(row.confidence) if row.confidence is not None else 0.0,
                "segment_id": row.segment_id,
                "episode_title": row.episode_title,
                "start_ms": int(row.start_ms or 0),
                "end_ms": int(row.end_ms or 0),
                "jump_url": jump_url(row.episode_id, int(row.start_ms or 0)),
            }
        )
    llm = _open_llm()
    stances = []
    for stance in _STANCE_ORDER:
        if stance not in grouped:
            continue
        stance_claims = grouped[stance]
        stances.append(
            {
                "stance": stance,
                "summary": _summarize_stance(llm, stance, stance_claims),
                "claims": stance_claims,
            }
        )
    # 规格 §7.4：有效 claims（confidence>=0.5）< 2 → insufficient_evidence=INSUFFICIENT_CLAIMS
    valid_claims = [row for row in rows if (row.confidence or 0.0) >= 0.5]
    has_evidence = len(valid_claims) >= 2
    return {
        "topic_id": topic.id,
        "topic_name": topic.name,
        "insufficient_evidence": not has_evidence,
        "insufficient_evidence_reason": None if has_evidence else "INSUFFICIENT_CLAIMS",
        "stances": stances,
    }

_GRAPH_SEGMENT_LIMIT = 50


@app.get("/topics/{topic_id}/graph")
def topic_graph(topic_id: str, depth: int = 2) -> Dict:
    """主题知识图谱（对齐 `openapi.yaml` `GraphData`）。

    依契约 `GraphNodeType`/`GraphEdgeType` 构图：TOPIC -MENTIONS-> SEGMENT
    -FROM_EPISODE-> EPISODE（`depth>=2` 时 EPISODE -RELATED_TO-> PODCAST）。
    跨播客轮流取样，每集最多两段，优先展示提及主题的原文及后续语境。topic 不存在 → 404。
    """
    depth = max(1, min(depth, 3))
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            topic = session.execute(
                text("SELECT id, name FROM topics WHERE id = :t"), {"t": topic_id}
            ).fetchone()
            if topic is None:
                raise HTTPException(status_code=404, detail="topic 不存在")
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id = 'current'")
            ).scalar()
            phrase = topic.name.strip().lower()
            terms = [term for term in re.split(r"[\s与和及/、·]+", phrase) if len(term) >= 2]
            if len(terms) == 1 and re.fullmatch(r"[\u4e00-\u9fff]{3,10}", terms[0]):
                word = terms[0]
                terms = [word[index : index + 2] for index in range(len(word) - 1)]
            term_params = {f"term{i}": term for i, term in enumerate(dict.fromkeys(terms))}
            term_match = " OR ".join(f"INSTR(LOWER(s.text), :{key}) > 0" for key in term_params) or "0 = 1"
            context_rows = session.execute(
                text(
                    "WITH candidates AS ("
                    " SELECT st.segment_id, st.score, s.episode_id, s.text, s.start_ms, s.end_ms, e.podcast_id, "
                    " CASE WHEN INSTR(LOWER(s.text), :phrase) > 0 THEN 2 "
                    f" WHEN {term_match} THEN 1 ELSE 0 END AS topic_match, "
                    " CASE WHEN INSTR(LOWER(e.title), :phrase) > 0 THEN 1 ELSE 0 END AS title_match "
                    " FROM segment_topics st JOIN segments s ON s.id = st.segment_id "
                    " JOIN episodes e ON e.id = s.episode_id "
                    " WHERE st.topic_id = :t AND st.release_id = :rel"
                    "), episode_samples AS ("
                    " SELECT candidates.*, ROW_NUMBER() OVER (PARTITION BY episode_id ORDER BY topic_match DESC, "
                    " CASE WHEN end_ms - start_ms >= 3000 THEN 0 ELSE 1 END, "
                    " score DESC, start_ms, segment_id) AS episode_rank FROM candidates"
                    "), podcast_samples AS ("
                    " SELECT episode_samples.*, ROW_NUMBER() OVER (PARTITION BY podcast_id "
                    " ORDER BY episode_rank, topic_match DESC, title_match DESC, score DESC, segment_id) AS podcast_rank "
                    " FROM episode_samples WHERE episode_rank <= 2"
                    "), picked AS ("
                    " SELECT * FROM podcast_samples "
                    " ORDER BY podcast_rank, topic_match DESC, score DESC, segment_id LIMIT :limit"
                    ") SELECT p.segment_id, p.score, p.episode_id, p.text, p.start_ms, ctx.text AS context_text "
                    "FROM picked p LEFT JOIN segments ctx ON ctx.episode_id = p.episode_id "
                    "AND ctx.start_ms > p.start_ms AND ctx.start_ms < p.start_ms + 10000 "
                    "ORDER BY p.podcast_rank, p.topic_match DESC, p.score DESC, p.segment_id, ctx.start_ms, ctx.id"
                ),
                {"t": topic_id, "rel": active, "limit": _GRAPH_SEGMENT_LIMIT, "phrase": phrase, **term_params},
            ).fetchall()
            segment_map = {}
            excerpts: Dict[str, List[str]] = {}
            for row in context_rows:
                segment_map.setdefault(row.segment_id, row)
                parts = excerpts.setdefault(row.segment_id, [(row.text or "").strip()])
                if row.context_text and row.context_text.strip():
                    parts.append(row.context_text.strip())
            seg_rows = list(segment_map.values())
            episode_ids = sorted({row.episode_id for row in seg_rows if row.episode_id})
            ep_rows = []
            if episode_ids:
                ep_rows = session.execute(
                    text(
                        "SELECT id, podcast_id, title FROM episodes WHERE id IN :ids"
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": episode_ids},
                ).fetchall()
            podcast_rows = []
            if depth >= 2 and ep_rows:
                pod_ids = sorted({row.podcast_id for row in ep_rows if row.podcast_id})
                if pod_ids:
                    podcast_rows = session.execute(
                        text("SELECT id, title FROM podcasts WHERE id IN :ids").bindparams(
                            bindparam("ids", expanding=True)
                        ),
                        {"ids": pod_ids},
                    ).fetchall()
    finally:
        engine.dispose()

    nodes: List[Dict] = [
        {"id": topic.id, "label": topic.name, "type": "TOPIC", "score": None}
    ]
    edges: List[Dict] = []
    for row in seg_rows:
        score = float(row.score) if row.score is not None else None
        excerpt = " ".join(part for part in excerpts[row.segment_id] if part)
        nodes.append(
            {
                "id": row.segment_id,
                "label": f"{excerpt[:120]}…" if len(excerpt) > 120 else excerpt,
                "type": "SEGMENT",
                "score": score,
                "start_ms": row.start_ms,
                "jump_url": jump_url(row.episode_id, row.start_ms),
            }
        )
        edges.append(
            {"source": topic.id, "target": row.segment_id, "type": "MENTIONS", "weight": score}
        )
    for row in ep_rows:
        nodes.append({"id": row.id, "label": row.title, "type": "EPISODE", "score": None, "jump_url": f"/episode/{row.id}"})
    seen_episode_edges = set()
    for row in seg_rows:
        if row.episode_id and row.segment_id not in seen_episode_edges:
            seen_episode_edges.add(row.segment_id)
            edges.append(
                {"source": row.segment_id, "target": row.episode_id, "type": "FROM_EPISODE", "weight": None}
            )
    if depth >= 2:
        for row in podcast_rows:
            nodes.append({"id": row.id, "label": row.title, "type": "PODCAST", "score": None})
        for row in ep_rows:
            if row.podcast_id:
                edges.append(
                    {"source": row.id, "target": row.podcast_id, "type": "RELATED_TO", "weight": None}
                )
    return {"nodes": nodes, "edges": edges}

def _parse_dt(value):
    if value is None:
        return None
    if hasattr(value, "year"):
        return value
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _bucket_key(moment, range_: str) -> str:
    if range_ == "year":
        return f"{moment.year:04d}"
    if range_ == "week":
        iso = moment.isocalendar()
        return f"{iso[0]:04d}-W{iso[1]:02d}"
    return f"{moment.year:04d}-{moment.month:02d}"


@app.get("/topics/{topic_id}/trend")
def topic_trend(
    topic_id: str, range: str = Query("month", pattern="^(week|month|year)$")
) -> Dict:
    """主题趋势（对齐 `openapi.yaml` `TrendResponse`）。

    统计口径：该主题在**当前有效 release** 关联的 segment 所属 episode 的
    `published_at` 按 `range`（week/month/year）分桶计数（升序）。topic 不存在 → 404。
    无 `published_at` 的 episode 不计入。`keywords` 暂为空（不伪造）。只读。
    """
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            topic = session.execute(
                text("SELECT id, name FROM topics WHERE id = :t"), {"t": topic_id}
            ).fetchone()
            if topic is None:
                raise HTTPException(status_code=404, detail="topic 不存在")
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id = 'current'")
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT e.published_at FROM segment_topics st "
                    "JOIN segments s ON s.id = st.segment_id "
                    "JOIN episodes e ON e.id = s.episode_id "
                    "WHERE st.topic_id = :t AND st.release_id = :rel"
                ),
                {"t": topic_id, "rel": active},
            ).fetchall()
    finally:
        engine.dispose()

    counts: Dict[str, int] = {}
    for row in rows:
        moment = _parse_dt(row.published_at)
        if moment is None:
            continue
        key = _bucket_key(moment, range)
        counts[key] = counts.get(key, 0) + 1
    points = [
        {"bucket": bucket, "count": counts[bucket], "keywords": []}
        for bucket in sorted(counts)
    ]
    return {"topic_id": topic_id, "range": range, "points": points}


def _recommendation_labels(interests: list[str] | None) -> list[str]:
    if interests is None:
        return []
    try:
        return normalize_interests(interests)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _recommendation_hits(client, vector: list[float], limit: int, exclude: list[str] | None = None) -> list[Dict]:
    try:
        result = client.search(
            SEGMENT_INDEX_ALIAS,
            build_knn_search_params(
                vector, size=min(SEARCH_CANDIDATE_LIMIT, max(50, limit * 6)), exclude_episode_ids=exclude,
            ),
        )
    except SearchIndexError as exc:
        raise HTTPException(status_code=503, detail=f"推荐索引不可用：{exc}") from exc
    return parse_search_response(result, mode="semantic")["items"]


def _embed_recommendation_queries(queries: list[str]) -> list[list[float]]:
    try:
        return _open_query_embedder().embed_queries(queries)
    except AnalyzerError as exc:
        raise HTTPException(status_code=503, detail=f"embedding 不可用：{exc}") from exc


def _with_recommendation_covers(items: list[Dict]) -> list[Dict]:
    if not items or not os.environ.get("DATABASE_URL"):
        return items
    statement = text(
        "SELECT e.id, COALESCE(e.image_url, p.image_url) AS cover_url "
        "FROM episodes e LEFT JOIN podcasts p ON p.id = e.podcast_id WHERE e.id IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            rows = session.execute(statement, {"ids": [item["episode_id"] for item in items]})
            covers = {row.id: row.cover_url for row in rows}
    finally:
        engine.dispose()
    return [{**item, "cover_url": covers.get(item["episode_id"])} for item in items]


@app.get("/recommendations/home")
def recommendations_home(
    user_id: Optional[str] = None,
    limit: int = 10,
    interests: Optional[List[str]] = Query(None),
) -> Dict:
    """Return manual interest recommendations or latest episodes without activity."""
    limit = max(1, min(limit, 50))
    labels = _recommendation_labels(interests)
    if labels:
        vector = _embed_recommendation_queries(["；".join(labels)])[0]
        hits = _recommendation_hits(_open_search_client(), vector, limit)
        return {"sections": [{
            "type": "INTEREST_MATCH",
            "title": "与你的兴趣相关的播客片段",
            "items": _with_recommendation_covers(recommendation_items(hits, labels, limit)),
        }]}
    return _latest_recommendations(limit)


@app.post("/recommendations/home", response_model=RecommendationResponse)
def recommendations_from_history(
    payload: RecommendationHistoryRequest, limit: int = Query(10, ge=1, le=50),
) -> Dict:
    """Rank related segments using a bounded, newest-first browser history."""
    if not payload.activity:
        return recommendations_home(limit=limit, interests=payload.interests)

    labels = _recommendation_labels(payload.interests)
    listened = {entry.episode_id for entry in payload.activity if isinstance(entry, ListenActivity)}
    recent = [(entry, 0.75 ** rank) for rank, entry in enumerate(recent_activities(payload.activity))]
    text_seeds: list[tuple[str, float, str]] = []
    vector_seeds: list[tuple[list[float], float, str]] = []
    for entry, weight in recent:
        if isinstance(entry, SearchActivity):
            label = entry.query if len(entry.query) <= 60 else f"{entry.query[:60]}…"
            text_seeds.append((entry.query, weight, f"与你最近搜索的“{label}”相关"))

    if listened:
        session_factory, engine = _open()
        model = (os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL).strip()
        try:
            with session_factory() as session:
                for entry, weight in recent:
                    if isinstance(entry, ListenActivity):
                        seed = listening_vector(session, entry, model)
                        if seed:
                            title, vector = seed
                            vector_seeds.append((vector, 1.1 * weight, f"与你收听过的《{title}》片段相关"))
        finally:
            engine.dispose()

    if labels:
        text_seeds.append(("；".join(labels), 0.6, interest_reason(labels)))
    if text_seeds:
        vectors = _embed_recommendation_queries([query for query, _, _ in text_seeds])
        vector_seeds.extend((vector, weight, reason) for vector, (_, weight, reason) in zip(vectors, text_seeds))

    if vector_seeds:
        client = _open_search_client()
        exclude = sorted(listened)
        matches = (
            (_recommendation_hits(client, vector, limit, exclude), weight, reason)
            for vector, weight, reason in vector_seeds
        )
        items = history_recommendation_items(matches, listened, limit)
        if items:
            return {"sections": [{
                "type": "HISTORY_MATCH", "title": "根据你的搜索和收听推荐",
                "items": _with_recommendation_covers(items),
            }]}
    return _latest_recommendations(limit)


def _latest_recommendations(limit: int) -> Dict:
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            rows = session.execute(
                text(
                    "SELECT e.id, e.title, COALESCE(e.image_url, p.image_url) AS cover_url "
                    "FROM episodes e JOIN podcasts p ON p.id = e.podcast_id "
                    "WHERE e.status = 'INDEXED' "
                    "ORDER BY e.published_at DESC, e.id LIMIT :limit"
                ),
                {"limit": limit},
            ).fetchall()
    finally:
        engine.dispose()
    items = [
        {
            "item_type": "EPISODE",
            "episode_id": row.id,
            "segment_id": None,
            "title": row.title,
            "cover_url": row.cover_url,
            "reason": "最新上线",
            "score": 1.0,
            "start_ms": None,
            "end_ms": None,
            "jump_url": f"/episode/{row.id}",
        }
        for row in rows
    ]
    return {"sections": [{"type": "LATEST_EPISODES", "title": "最新上线", "items": items}]}


_QA_DEFAULT_TOP_K = 8

_QA_SYSTEM = (
    "你是播客知识助手。仅依据用户提供的【参考片段】回答，不得编造；"
    "若参考不足以回答，请明确说明证据不足。回答末尾用 [n] 标注依据的片段编号。"
)


def _open_llm():
    """按 `LLM_*` 构造 provider；未配置 → None（qa 走降级）。"""
    return provider_from_env(os.environ)


@app.post("/qa/ask")
def qa_ask(payload: Dict) -> Dict:
    """有来源问答（对齐 `openapi.yaml` `QAResponse`；规格 §7.5）。

    语义检索取**真实 citations**；配置 LLM（`LLM_API_KEY` 等）后据此**生成带引用答案**。
    未配置 / 调用失败 / 置信不足 → 降级：`insufficient_evidence=true`，
    reason 优先级 `NO_CITATIONS > LOW_CONFIDENCE`。**不伪造答案**。
    """
    question = (payload.get("question") or "").strip()
    top_k = payload.get("top_k")
    if not question:
        raise HTTPException(status_code=422, detail="question 不能为空")
    if not isinstance(top_k, int) or top_k < 1:
        top_k = _QA_DEFAULT_TOP_K

    client = _open_search_client()
    vector = _open_query_embedder().embed_queries([question])[0]
    try:
        parsed = parse_search_response(
            client.search(
                SEGMENT_INDEX_ALIAS, build_knn_search_params(vector, size=min(top_k, 50))
            ),
            mode="semantic",
        )
    except SearchIndexError as exc:
        raise HTTPException(status_code=503, detail=f"检索后端不可用：{exc}") from exc
    except AnalyzerError as exc:
        raise HTTPException(status_code=503, detail=f"embedding 不可用：{exc}") from exc

    hits = parsed["items"]
    citations = [
        {
            "segment_id": hit["segment_id"],
            "episode_title": hit.get("episode_title", ""),
            "start_ms": int(hit.get("start_ms") or 0),
            "end_ms": int(hit.get("end_ms") or 0),
            "jump_url": hit.get("jump_url", ""),
        }
        for hit in hits
    ]
    if not citations:
        return {
            "answer": "",
            "confidence": 0.0,
            "insufficient_evidence": True,
            "insufficient_evidence_reason": "NO_CITATIONS",
            "citations": [],
        }

    scores = [float((hit.get("scores") or {}).get("vector") or 0.0) for hit in hits]
    avg_score = max(0.0, min(1.0, (sum(scores) / len(scores)) if scores else 0.0))
    coverage = min(1.0, len(citations) / float(min(top_k, 50)))
    # 规格 §7.5 近似：0.4·检索分均值 + 0.4·引用覆盖率 + 0.2·证据充足度（覆盖率此处取 1.0）
    confidence = round(0.4 * avg_score + 0.4 * 1.0 + 0.2 * coverage, 4)

    llm = _open_llm()
    if llm is None:
        return {
            "answer": "",
            "confidence": 0.0,
            "insufficient_evidence": True,
            "insufficient_evidence_reason": "LOW_CONFIDENCE",
            "citations": citations,
        }

    contexts = "\n\n".join(
        f"[{index + 1}] ({hit.get('episode_title', '')} "
        f"{int(hit.get('start_ms') or 0) // 1000}s) {hit.get('text', '')}"
        for index, hit in enumerate(hits)
    )
    messages = [
        {"role": "system", "content": _QA_SYSTEM},
        {"role": "user", "content": f"参考片段：\n{contexts}\n\n问题：{question}"},
    ]
    try:
        answer = llm.chat(messages, max_tokens=512).strip()
    except LLMError:
        return {
            "answer": "",
            "confidence": 0.0,
            "insufficient_evidence": True,
            "insufficient_evidence_reason": "LOW_CONFIDENCE",
            "citations": citations,
        }

    low = confidence < 0.5 or not answer
    return {
        "answer": answer,
        "confidence": confidence,
        "insufficient_evidence": low,
        "insufficient_evidence_reason": "LOW_CONFIDENCE" if low else None,
        "citations": citations,
    }

def _experiments_dir() -> Path:
    """实验结果目录（`EXPERIMENTS_DIR` 可覆盖；默认仓库根 `data/experiments`）。"""
    override = (os.environ.get("EXPERIMENTS_DIR") or "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "data" / "experiments"


@app.get("/admin/experiments/search")
def admin_experiments_search(experiment_id: Optional[str] = None) -> Dict:
    """检索实验对比结果（对齐 `openapi.yaml` `ExperimentSearchResponse`）。**只读**。

    读取实验 CLI（`scripts/run_search_experiment.py`）写入的 JSON：指定 `experiment_id`
    则读取该次；否则返回**最新一次**；无结果返回**空对象** `{}`。
    """
    directory = _experiments_dir()
    if not directory.is_dir():
        return {}
    if experiment_id:
        target = directory / f"{experiment_id}.json"
        if not target.is_file():
            return {}
        return json.loads(target.read_text(encoding="utf-8"))
    files = sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {}
    return json.loads(files[0].read_text(encoding="utf-8"))

@app.get("/discover")
def discover(q: str = Query(..., min_length=1), max_results: int = 8) -> Dict:
    """Podcast Index **只读发现**：按关键词搜播客 → 候选 feed 列表（含是否已入库）。**不写库**。

    - 需 `PODCAST_INDEX_API_KEY` / `PODCAST_INDEX_API_SECRET`（缺失 → 501）；
    - 网络/API 失败 → 503（如实，不伪造）。
    """
    try:
        config = PodcastIndexConfig.from_env(os.environ)
    except PodcastIndexConfigError as exc:
        raise HTTPException(status_code=501, detail=f"Podcast Index 未配置：{exc}") from exc
    client = PodcastIndexClient(config)
    try:
        feeds = client.search_by_term(q, max_results=max(1, min(max_results, 20)))
    except PodcastIndexError as exc:
        raise HTTPException(status_code=503, detail=f"Podcast Index 不可用：{exc}") from exc

    session_factory, engine = _open()
    items: List[Dict] = []
    try:
        with session_factory() as session:
            for feed in feeds:
                candidate = build_candidate(feed)
                existing = find_existing_podcast_id(session, candidate.rss_url)
                items.append(
                    {
                        "feed_id": candidate.feed_id,
                        "title": candidate.title,
                        "rss_url": candidate.rss_url,
                        "already_in_db": existing is not None,
                        "podcast_id": existing,
                        "missing_fields": list(candidate.missing_fields),
                    }
                )
    finally:
        engine.dispose()
    return {"query": q, "count": len(items), "items": items}

def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    return slug[:40] or "podcast"


@app.post("/feeds")
def adopt_feed(payload: Dict) -> Dict:
    """「发现 → 采集」闭环：把给定 RSS 纳入采集并**立即抓取**入库 + 授权 + 建任务。

    - body：`{rss_url, podcast_id?, title?, feed_id?, authorized?=true}`
    - 行为：采集该 feed（幂等写 podcast/episodes）→ 建 DOWNLOAD 任务 →（默认）授权播客；
      之后 worker 自动完成 下载 → 转写 → 分析 → 索引。
    - **写操作**（会写业务库与任务队列）；`authorized` 表示调用方确认可处理该播客（版权）。
    """
    rss_url = (payload.get("rss_url") or "").strip()
    if not rss_url:
        raise HTTPException(status_code=422, detail="rss_url 不能为空")

    feed_id = str(payload.get("feed_id") or "").strip()
    podcast_id = (payload.get("podcast_id") or "").strip()
    authorized = bool(payload.get("authorized", True))

    session_factory, engine = session_factory_from_env(os.environ)
    try:
        # 同 rss_url 已在库 → 复用其 podcast_id（避免 uq_podcasts_rss_url 冲突；幂等）
        with session_factory() as session:
            existing_id = find_existing_podcast_id(session, rss_url)
        if existing_id:
            podcast_id = existing_id
        elif not podcast_id:
            podcast_id = (
                f"pi-{feed_id}" if feed_id else _slugify(str(payload.get("title") or rss_url))
            )
        stats = collect_feeds(session_factory, HttpFeedFetcher(), [FeedSpec(podcast_id, rss_url)])
        if stats.feeds_ok == 0:
            raise HTTPException(status_code=502, detail="采集失败（RSS 抓取或解析错误）")
        if authorized:
            with session_factory() as session:
                session.execute(
                    text("UPDATE podcasts SET allowed_for_processing = 1 WHERE id = :p"),
                    {"p": podcast_id},
                )
                session.commit()
    finally:
        engine.dispose()
    return {
        "podcast_id": podcast_id,
        "rss_url": rss_url,
        "authorized": authorized,
        "episodes_new": stats.episodes_new,
        "episodes_existing": stats.episodes_existing,
        "jobs_created": stats.jobs_created,
    }
