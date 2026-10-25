"""Worker 生产入口（OP-012）。

`main()` 负责：配置日志 → 构建资源（DB session 工厂、真实 Kafka Publisher、存储、ProcessorRegistry、
WorkerRunner）→ 安装 SIGINT/SIGTERM 优雅退出 → 运行 `WorkerRuntime` → 关闭资源。

约束：
- 复用 `WorkerRunner`/`ProcessorRegistry`/`DownloadProcessor`/`PublishEventProcessor`，**不重写 Runner**。
- 默认**仅注册 `DOWNLOAD` + `PUBLISH_EVENT`**；未实现真实 ASR，故 `TRANSCRIBE` **默认不注册**
  （不得以 `FakeTranscriber` 冒充生产，也不得以改状态机掩盖未实现能力）。
- 生产 Publisher 必须 `publisher_from_env()`（真实 Kafka）；缺 `KAFKA_BOOTSTRAP` 或 `DATABASE_URL` → **启动失败**（不静默降级）。
- 初始化中途失败会**释放已创建资源**；正常/异常退出时关闭 Publisher 并 dispose Engine。
"""
from __future__ import annotations

import logging
import os
import signal
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional

from sqlalchemy.engine import Engine

from services.api.app.db.session import SessionFactory, session_factory_from_env
from services.api.app.models.processing_job import JobType
from services.collector.feeds import load_feed_specs
from services.collector.fetcher import HttpFeedFetcher
from services.collector.scheduler import collect_feeds
from services.worker.download_processor import DownloadProcessor
from services.worker.events import EventPublisher, publisher_from_env
from services.worker.processors import ProcessorRegistry
from services.worker.publish_processor import PublishEventProcessor
from services.worker.runner import WorkerRunner
from services.worker.runtime import RuntimeConfig, WorkerRuntime
from services.worker.storage import LocalFilesystemAudioStore

logger = logging.getLogger("podcastark.worker")

# 相对 AUDIO_STORAGE_ROOT 的稳定解析基准 = 仓库根（不随启动工作目录变化）
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUDIO_STORAGE_ROOT = "data/audio"


def resolve_storage_root(env: Optional[Dict[str, str]] = None) -> Path:
    """解析音频存储根：绝对路径原样使用；**相对路径以仓库根为基准**（稳定基准，不随 cwd 变化）。"""
    source = env if env is not None else os.environ
    raw = source.get("AUDIO_STORAGE_ROOT") or DEFAULT_AUDIO_STORAGE_ROOT
    path = Path(raw)
    return path.resolve() if path.is_absolute() else (REPO_ROOT / path).resolve()


def build_default_registry(
    *, store: LocalFilesystemAudioStore, publisher: EventPublisher, transcriber=None
) -> ProcessorRegistry:
    """生产默认注册集：**仅 `DOWNLOAD` + `PUBLISH_EVENT`**。

    `TRANSCRIBE` 仅在显式传入真实 `transcriber` 时注册（默认不注册）。
    """
    registry = ProcessorRegistry()
    registry.register(DownloadProcessor(store))
    registry.register(PublishEventProcessor(publisher))
    if transcriber is not None:
        from services.worker.transcribe_processor import TranscribeProcessor

        registry.register(TranscribeProcessor(store, transcriber))
    return registry


def _build_collector(env, session_factory) -> Optional[Callable[[], object]]:
    """配置了 Feed 源时构建采集调度器；未配置则返回 None（Worker 仍正常运行，仅记录日志）。"""
    feeds = load_feed_specs(env)  # 非法配置 → FeedConfigError（fail-fast；由 build_components 释放资源）
    if not feeds:
        logger.info("未配置采集 Feed（COLLECTOR_FEEDS_FILE / COLLECTOR_FEEDS），跳过采集调度")
        return None
    fetcher = HttpFeedFetcher()
    logger.info("已配置 %d 个采集 Feed", len(feeds))

    def _run_collect() -> None:
        stats = collect_feeds(session_factory, fetcher, feeds)
        logger.info(
            "采集轮次完成：feeds_ok=%d feeds_failed=%d new=%d existing=%d skipped=%d jobs=%d events=%d",
            stats.feeds_ok,
            stats.feeds_failed,
            stats.episodes_new,
            stats.episodes_existing,
            stats.episodes_skipped,
            stats.jobs_created,
            stats.events_created,
        )

    return _run_collect


@dataclass
class WorkerComponents:
    session_factory: SessionFactory
    engine: Engine
    store: LocalFilesystemAudioStore
    registry: ProcessorRegistry
    runner: WorkerRunner
    publisher: EventPublisher
    config: RuntimeConfig
    collector: Optional[Callable[[], object]] = None

    def close(self) -> None:
        """正常/异常退出：关闭 Publisher（冲刷）并 dispose Engine。"""
        try:
            self.publisher.close()
        finally:
            self.engine.dispose()


def build_components(env: Optional[Dict[str, str]] = None, *, transcriber=None) -> WorkerComponents:
    """构建全部资源；**中途失败自动释放已创建资源**（engine / publisher）。"""
    session_factory, engine = session_factory_from_env(env)  # 缺 DATABASE_URL → 此步抛出、无资源泄漏
    publisher: Optional[EventPublisher] = None
    try:
        publisher = publisher_from_env(env)  # 缺 KAFKA_BOOTSTRAP → 抛出，下方释放 engine
        store = LocalFilesystemAudioStore(resolve_storage_root(env))
        registry = build_default_registry(store=store, publisher=publisher, transcriber=transcriber)
        runner = WorkerRunner(registry)
        config = RuntimeConfig.from_env(env)
        collector = _build_collector(env, session_factory)
    except BaseException:
        if publisher is not None:
            publisher.close()
        engine.dispose()
        raise
    return WorkerComponents(
        session_factory=session_factory,
        engine=engine,
        store=store,
        registry=registry,
        runner=runner,
        publisher=publisher,
        config=config,
        collector=collector,
    )


def install_signal_handlers(stop_event: threading.Event, *, logger_=None) -> None:
    """安装 SIGINT/SIGTERM → 置位 `stop_event`（优雅退出，不强中断事务）。"""
    log = logger_ or logger

    def _handler(signum, _frame):
        log.info("收到信号 %s，准备优雅退出", signum)
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):  # 非主线程或平台不支持
            pass


def main(argv=None) -> int:
    level = (os.environ.get("LOG_LEVEL") or "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    components = build_components()  # 缺 DATABASE_URL / KAFKA_BOOTSTRAP → fail fast
    try:
        stop_event = threading.Event()
        install_signal_handlers(stop_event)
        runtime = WorkerRuntime(
            components.runner,
            components.session_factory,
            config=components.config,
            stop_event=stop_event,
            collector=components.collector,
        )
        logger.info(
            "Worker 启动：注册处理器=%s，音频存储根=%s",
            [t.value for t in components.registry.registered_types()],
            components.store.root,
        )
        runtime.run()
        logger.info("Worker 已退出")
        return 0
    finally:
        components.close()


if __name__ == "__main__":
    raise SystemExit(main())