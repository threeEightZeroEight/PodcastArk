"""PodcastArk 统一运行入口（`python -m services.cli <command>`）。

命令：
- `check`    只读自检：必需配置、数据库连通、迁移版本、依赖；不修改数据。
- `collect`  执行一次 RSS 采集（复用 Collector）。
- `worker`   持续领取并处理**已允许**的任务，支持优雅退出（不启动采集调度）。
- `run`      按配置启动采集定时调度 + Worker（同一 `WorkerRuntime` 循环）。
- `health`   本地健康检查：进程存活、数据库可用、迁移状态、可选外部服务（Kafka/ES）。

复用而非重写：`session_factory_from_env` / `resolve_storage_root` / `build_default_registry` /
`WorkerRunner` / `WorkerRuntime` / `RuntimeConfig` / `collect_feeds` / `load_feed_specs`。
**不**自动扩大授权范围；Kafka/ES 未配置时明确报告为 disabled，且不阻止基础采集流程。
"""
from __future__ import annotations

import argparse
import logging
import os
import threading
from typing import Dict, Optional, Tuple

from sqlalchemy import text

from services.api.app.db.session import session_factory_from_env
from services.api.app.models.processing_job import JobType
from services.collector.discovery import build_candidate, preview, unknown_preview
from services.collector.feeds import FeedConfigError, load_feed_specs
from services.collector.fetcher import HttpFeedFetcher
from services.collector.podcast_index import (
    PodcastIndexClient,
    PodcastIndexConfig,
    PodcastIndexConfigError,
    PodcastIndexError,
)
from services.collector.scheduler import collect_feeds
from services.worker import main as worker_main
from services.worker.download_precheck import preflight_download_job
from services.worker.download_processor import DownloadProcessor
from services.worker.events import EventPublisher, publisher_from_env
from services.worker.processors import ProcessorRegistry
from services.worker.runner import WorkerRunner
from services.worker.runtime import RuntimeConfig, WorkerRuntime
from services.worker.storage import LocalFilesystemAudioStore

EXPECTED_MIGRATION = "0007_episode_artwork"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2
EXIT_DB = 3
EXIT_MIGRATION = 4

logger = logging.getLogger("podcastark.cli")

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"

# HTTP 客户端库在 INFO 级别会打印完整请求 URL（含查询参数，可能带令牌）→ 统一降为 WARNING。
_HTTP_LOGGERS = ("httpx", "httpcore", "h11", "urllib3")


def _configure_logging(level_name: Optional[str] = None) -> None:
    level = (level_name or os.environ.get("LOG_LEVEL") or "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO), format=_LOG_FORMAT)
    for name in _HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _out(message: str) -> None:
    print(message, flush=True)


def _env_flag(env: Dict[str, str], name: str) -> bool:
    return (env.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def _optional_publisher(env: Dict[str, str]) -> Optional[EventPublisher]:
    """真实 Kafka 发布器（可用时返回实例）；未配置 → `None`（**不伪装成功**）。"""
    try:
        return publisher_from_env(env)
    except ValueError as exc:
        logger.warning("Kafka 未启用：%s（PUBLISH_EVENT 不注册，事件任务保持 PENDING）", exc)
        return None


def _migration_version(env: Dict[str, str]) -> Tuple[Optional[str], Optional[str]]:
    """返回 `(version, error)`；只读读取 `alembic_version`。"""
    try:
        _sf, engine = session_factory_from_env(env)
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            try:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            except Exception as exc:  # noqa: BLE001 - 表缺失/不可读
                return None, f"alembic_version 不可读：{exc}"
        return (str(version) if version is not None else None), None
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    finally:
        engine.dispose()


def _kafka_status(env: Dict[str, str], *, timeout: float = 3.0) -> str:
    """Kafka 状态三态：`disabled`（未配置）/ `unavailable(no_client)` / `unreachable` / `connected`。

    **不把未连接的服务报告为正常**；探测使用有界超时。
    """
    bootstrap = (env.get("KAFKA_BOOTSTRAP") or "").strip()
    if not bootstrap:
        return "disabled"
    try:
        from confluent_kafka.admin import AdminClient
    except ImportError:  # pragma: no cover - 依赖缺失
        return "unavailable(no_client)"
    try:
        admin = AdminClient(
            {
                "bootstrap.servers": bootstrap,
                "socket.timeout.ms": int(timeout * 1000),

            }
        )
        admin.list_topics(timeout=timeout)
        return "connected"
    except Exception:  # noqa: BLE001 - 任何连接/元数据失败均视为不可达
        return "unreachable"


def _report_extras(env: Dict[str, str]) -> None:
    _out(f"kafka={_kafka_status(env)}")
    es_enabled = _env_flag(env, "INDEX_ENABLED")
    import importlib.util

    es_client = importlib.util.find_spec("elasticsearch") is not None
    if es_enabled and not es_client:
        es = "unavailable(no_client)"
    elif es_enabled:
        es = "enabled"
    else:
        es = "disabled"
    _out(f"elasticsearch={es}")


def cmd_check(env: Dict[str, str], *, argv=None) -> int:
    """只读自检：配置 / 数据库 / 迁移 / 可选服务。"""
    url = (env.get("DATABASE_URL") or "").strip()
    _out(f"database_url={'SET' if url else 'MISSING'}")
    _report_extras(env)
    if not url:
        _out("check=FAILED reason=DATABASE_URL 未配置")
        return EXIT_CONFIG

    version, error = _migration_version(env)
    if error is not None:
        _out(f"db=unavailable error={error}")
        _out("check=FAILED reason=数据库不可用")
        return EXIT_DB
    _out("db=available")
    _out(f"migration_version={version}")
    if version != EXPECTED_MIGRATION:
        _out(f"check=FAILED reason=迁移不匹配（期望 {EXPECTED_MIGRATION}）")
        return EXIT_MIGRATION
    _out("check=OK")
    return EXIT_OK


def cmd_health(env: Dict[str, str], *, argv=None) -> int:
    """健康检查：进程存活 / 数据库 / 迁移 / 可选服务。"""
    _out("process=alive")
    _report_extras(env)
    version, error = _migration_version(env)
    if error is not None:
        _out(f"db=unavailable error={error}")
        _out("migration=unknown")
        _out("health=UNHEALTHY")
        return EXIT_DB
    _out("db=available")
    if version != EXPECTED_MIGRATION:
        _out(f"migration=mismatch version={version} expected={EXPECTED_MIGRATION}")
        _out("health=UNHEALTHY")
        return EXIT_MIGRATION
    _out(f"migration=ok version={version}")
    _out("health=HEALTHY")
    return EXIT_OK


def cmd_collect(env: Dict[str, str], *, argv=None) -> int:
    """执行一次 RSS 采集（不启动长期调度）。"""
    try:
        feeds = load_feed_specs(env)
    except FeedConfigError as exc:
        _out(f"collect=FAILED reason=Feed 配置非法：{exc}")
        return EXIT_CONFIG
    if not feeds:
        _out("collect=FAILED reason=未配置采集 Feed（COLLECTOR_FEEDS_FILE / COLLECTOR_FEEDS）")
        return EXIT_CONFIG

    session_factory, engine = session_factory_from_env(env)
    try:
        stats = collect_feeds(session_factory, HttpFeedFetcher(), feeds)
    finally:
        engine.dispose()
    _out(
        "collect feeds_total={} feeds_ok={} feeds_failed={} new={} existing={} skipped={} jobs={} events={}".format(
            stats.feeds_total,
            stats.feeds_ok,
            stats.feeds_failed,
            stats.episodes_new,
            stats.episodes_existing,
            stats.episodes_skipped,
            stats.jobs_created,
            stats.events_created,
        )
    )
    return EXIT_OK if stats.feeds_failed == 0 else EXIT_FAILED


def cmd_discover(env: Dict[str, str], *, term: str, max_results: int) -> int:
    """Podcast Index **只读**发现与预览：不写数据库、不改授权、不发事件。"""
    try:
        config = PodcastIndexConfig.from_env(env)
    except PodcastIndexConfigError as exc:
        _out(f"discover=FAILED reason={exc}")
        return EXIT_CONFIG
    client = PodcastIndexClient(config)
    try:
        feeds = client.search_by_term(term, max_results=max_results)
    except PodcastIndexError as exc:
        _out(f"discover=FAILED reason={type(exc).__name__}: {exc}")
        return EXIT_FAILED

    candidates = [build_candidate(feed) for feed in feeds]
    _out(f"discover_query={term!r} candidates={len(candidates)}")

    session_factory = None
    engine = None
    try:
        session_factory, engine = session_factory_from_env(env)
    except Exception:  # noqa: BLE001 - DB 不可用时仍可预览（标记未比对）
        session_factory = None

    try:
        if session_factory is None:
            rows = unknown_preview(candidates)
        else:
            with session_factory() as session:
                rows = preview(session, candidates)
    finally:
        if engine is not None:
            engine.dispose()

    for row in rows:
        _out(
            f"feed_id={row.feed_id} title={row.title} exists={row.exists} "
            f"matched_podcast_id={row.matched_podcast_id} basis={row.basis} "
            f"rss={row.rss_url_display} missing={list(row.missing_fields)} note={row.note}"
        )
    _out("discover=OK")
    return EXIT_OK


def cmd_download_one(env: Dict[str, str], *, job_id: str) -> int:
    """**单 Job** 下载：只读预检 → 原子领取 → 复用 `run_once(only_job_id=...)`。

    - 预检失败（job 不存在/类型或状态不符/未授权/URL 或路径不安全）→ **在领取前退出**，
      不置 `RUNNING`、不置 `FAILED`（无业务状态变更）。
    - 领取为原子 CAS；`DOWNLOAD` 领取时**强制校验 Podcast 已授权**，且仅处理该 job。
    """
    try:
        session_factory, engine = session_factory_from_env(env)
    except Exception as exc:  # noqa: BLE001
        _out(f"download-one=FAILED reason=数据库不可用：{exc}")
        return EXIT_DB

    try:
        with session_factory() as session:
            precheck = preflight_download_job(
                session,
                job_id,
                allow_non_public=_env_flag(env, "DOWNLOAD_ALLOW_NON_PUBLIC_HOSTS"),
            )
    finally:
        engine.dispose()

    if not precheck.ok:
        _out(f"download-one=REJECTED job_id={job_id} reasons={list(precheck.reasons)}")
        return EXIT_CONFIG
    _out(
        f"download-one=PRECHECK_OK job_id={job_id} episode={precheck.episode_id} "
        f"podcast={precheck.podcast_id} url={precheck.audio_url_redacted}"
    )

    session_factory, engine = session_factory_from_env(env)
    try:
        store = LocalFilesystemAudioStore(worker_main.resolve_storage_root(env))
        registry = ProcessorRegistry()
        registry.register(
            DownloadProcessor(
                store, allow_non_public=_env_flag(env, "DOWNLOAD_ALLOW_NON_PUBLIC_HOSTS")
            )
        )
        outcome = WorkerRunner(registry).run_once(
            session_factory, job_types=[JobType.DOWNLOAD], only_job_id=job_id
        )
    finally:
        engine.dispose()

    _out(
        f"download-one outcome={outcome.status} job_id={outcome.job_id} "
        f"error={outcome.error or '-'}"
    )
    return EXIT_OK if outcome.status == "succeeded" else EXIT_FAILED


def _log_outcome(outcome) -> None:
    """结构化执行结果（任务 ID / 结果 / 错误摘要；不记录凭据）。"""
    if outcome.status == "no_task":
        return
    logger.info(
        "job=%s status=%s error=%s", outcome.job_id, outcome.status, outcome.error or "-"
    )


def _run_worker(env: Dict[str, str], *, with_collector: bool) -> int:
    session_factory, engine = session_factory_from_env(env)
    publisher: Optional[EventPublisher] = None
    try:
        publisher = _optional_publisher(env)
        store = LocalFilesystemAudioStore(worker_main.resolve_storage_root(env))
        transcriber = worker_main._build_transcriber(env)
        analyzer = worker_main._build_analyzer(env)
        indexer = worker_main._build_indexer(env)
        registry = worker_main.build_default_registry(
            store=store,
            publisher=publisher,
            transcriber=transcriber,
            analyzer=analyzer,
            indexer=indexer,
        )
        config = RuntimeConfig.from_env(env)
        runner = WorkerRunner(registry, max_retries=config.max_retries)
        collector = worker_main._build_collector(env, session_factory) if with_collector else None
        if with_collector and collector is None:
            logger.warning("run 模式未配置采集 Feed：仅运行 Worker")

        stop_event = threading.Event()
        worker_main.install_signal_handlers(stop_event, logger_=logger)
        runtime = WorkerRuntime(
            runner,
            session_factory,
            config=config,
            stop_event=stop_event,
            collector=collector,
            on_iteration=_log_outcome,
        )
        logger.info(
            "启动：processors=%s storage=%s collector=%s kafka=%s concurrency=1",
            [t.value for t in registry.registered_types()],
            store.root,
            bool(collector),
            publisher is not None,
        )
        runtime.run()
        logger.info("已退出")
        return EXIT_OK
    finally:
        if publisher is not None:
            publisher.close()
        engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="podcastark", description="PodcastArk 统一运行入口")
    parser.add_argument(
        "--log-level", default=os.environ.get("LOG_LEVEL", "INFO"), help="日志级别（默认 INFO）"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="只读自检：配置/数据库/迁移")
    sub.add_parser("collect", help="执行一次 RSS 采集")
    sub.add_parser("worker", help="持续处理任务（不含采集调度）")
    sub.add_parser("run", help="采集定时调度 + Worker")
    sub.add_parser("health", help="本地健康检查")
    discover = sub.add_parser("discover", help="Podcast Index 只读发现与预览（不写库）")
    discover.add_argument("--q", required=True, help="搜索关键词")
    discover.add_argument("--max", type=int, default=5, dest="max_results", help="最大结果数（默认 5）")
    download_one = sub.add_parser("download-one", help="只处理指定的单个 DOWNLOAD 任务（预检+原子领取）")
    download_one.add_argument("--job-id", required=True, dest="job_id", help="要处理的 DOWNLOAD job id")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(args.log_level)
    env = dict(os.environ)
    if args.command == "check":
        return cmd_check(env)
    if args.command == "collect":
        return cmd_collect(env)
    if args.command == "worker":
        return _run_worker(env, with_collector=False)
    if args.command == "run":
        return _run_worker(env, with_collector=True)
    if args.command == "health":
        return cmd_health(env)
    if args.command == "discover":
        return cmd_discover(env, term=args.q, max_results=args.max_results)
    if args.command == "download-one":
        return cmd_download_one(env, job_id=args.job_id)
    return EXIT_CONFIG


if __name__ == "__main__":
    raise SystemExit(main())
