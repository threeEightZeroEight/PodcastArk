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


DEFAULT_WHISPER_CACHE_DIR = "data/models"


def resolve_whisper_cache_dir(env: Optional[Dict[str, str]] = None) -> str:
    """解析 whisper 模型缓存目录：绝对路径原样；**相对路径以仓库根为基准**（稳定基准，不随 cwd 变化）。"""
    source = env if env is not None else os.environ
    raw = source.get("WHISPER_CACHE_DIR") or DEFAULT_WHISPER_CACHE_DIR
    path = Path(raw)
    resolved = path.resolve() if path.is_absolute() else (REPO_ROOT / path).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return str(resolved)


def _env_flag(source: Dict[str, str], name: str, default: bool = False) -> bool:
    raw = (source.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _build_transcriber(env: Optional[Dict[str, str]] = None):
    """按 `TRANSCRIBE_ENABLED` 决定是否构建真实转写器。

    未启用 → 返回 `None`（**不导入/不加载/不下载模型**）。启用 → 构造 `WhisperTranscriber`（构造即加载模型，
    失败抛 `TranscriberInitError`，由 `build_components` 释放资源并 **fail-fast**，不静默回退 Fake）。
    """
    source = env if env is not None else os.environ
    if not _env_flag(source, "TRANSCRIBE_ENABLED", False):
        logger.info("TRANSCRIBE_ENABLED 未开启：不注册 TRANSCRIBE、不初始化模型")
        return None

    from services.worker.whisper_transcriber import WhisperTranscriber  # 延迟导入重型依赖

    model_name = (source.get("WHISPER_MODEL") or "small").strip() or "small"
    device = (source.get("WHISPER_DEVICE") or "cpu").strip() or "cpu"
    compute_type = (source.get("WHISPER_COMPUTE_TYPE") or "int8").strip() or "int8"
    language = (source.get("WHISPER_LANGUAGE") or "").strip() or None
    cache_dir = resolve_whisper_cache_dir(source)
    logger.info(
        "构建真实转写器：model=%s device=%s compute_type=%s cache_dir=%s",
        model_name,
        device,
        compute_type,
        cache_dir,
    )
    return WhisperTranscriber(
        model_name,
        device=device,
        compute_type=compute_type,
        download_root=cache_dir,
        language=language,
    )


def _build_analyzer(env: Optional[Dict[str, str]] = None):
    """按 `ANALYZE_ENABLED` 决定是否注册 Analyzer Processor。默认关闭。

    启用时按 `EMBEDDING_PROVIDER` 选择向量：默认 `RuleEmbeddingProvider`（规则式词袋向量，非语义模型）；
    `bge-m3` → 真实 BGE-M3 语义向量（需可选依赖组 embedding）。未启用 → 返回 `None`。
    """
    source = env if env is not None else os.environ
    if not _env_flag(source, "ANALYZE_ENABLED", False):
        logger.info("ANALYZE_ENABLED 未开启：不注册 ANALYZE、不构建 Provider")
        return None

    from services.worker.analyze_processor import AnalyzerProcessor
    from services.worker.rule_analyzers import (
        RuleClaimExtractor,
        RuleEmbeddingProvider,
        RuleSummaryProvider,
        RuleTopicProvider,
    )

    provider_name = (source.get("EMBEDDING_PROVIDER") or "").strip().lower()
    if provider_name in ("bge-m3", "bge_m3", "bge"):
        # 真实语义向量（BGE-M3）；与规则式词袋向量属**不同语义空间**，切换须重嵌入并重建索引。
        from services.worker.bge_embedder import BgeM3EmbeddingProvider

        embedder = BgeM3EmbeddingProvider(
            model_name=(source.get("EMBEDDING_MODEL") or "BAAI/bge-m3").strip(),
            dim=int(source.get("EMBEDDING_DIM") or 1024),
            device=(source.get("EMBEDDING_DEVICE") or "auto").strip(),
            cache_dir=(source.get("EMBEDDING_CACHE_DIR") or "data/models/embeddings").strip(),
        )
    else:
        # 默认：真实规则式词袋向量（非语义模型；能力边界详见 rule_analyzers 文档）。
        embedder = RuleEmbeddingProvider()

    return AnalyzerProcessor(
        embedder,
        RuleTopicProvider(),
        RuleClaimExtractor(),
        RuleSummaryProvider(),
    )


def _build_indexer(env: Optional[Dict[str, str]] = None):
    """按 `INDEX_ENABLED` 决定是否注册 Indexer Processor。默认关闭。

    - 未启用 → 返回 `None`（不注册 INDEX）。
    - 启用 → 使用**真实** `ElasticsearchIndexClient`（需 `ES_URL`）；缺 `ES_URL` → fail-fast（不回退 Fake）。
    """
    source = env if env is not None else os.environ
    if not _env_flag(source, "INDEX_ENABLED", False):
        logger.info("INDEX_ENABLED 未开启：不注册 INDEX")
        return None
    url = (source.get("ES_URL") or "").strip()
    if not url:
        raise RuntimeError("INDEX_ENABLED 已开启，但 ES_URL 未配置：拒绝构造（不回退 Fake）。")

    from services.worker.elasticsearch_index import ElasticsearchIndexClient
    from services.worker.index_processor import IndexProcessor

    return IndexProcessor(ElasticsearchIndexClient(url))


def build_default_registry(
    *,
    store: LocalFilesystemAudioStore,
    publisher: Optional[EventPublisher] = None,
    transcriber=None,
    analyzer=None,
    indexer=None,
) -> ProcessorRegistry:
    """生产默认注册集：**`DOWNLOAD`**（+ 提供 `publisher` 时 **`PUBLISH_EVENT`**）。

    `publisher=None` → **不注册** `PUBLISH_EVENT`（Kafka 未启用时，事件任务保持 PENDING，不伪装成功）。
    `TRANSCRIBE` 仅在显式传入真实 `transcriber` 时注册（默认不注册）。
    `ANALYZE` 仅在显式传入 `analyzer` 时注册（默认不注册，需 `ANALYZE_ENABLED`）。
    `INDEX` 仅在显式传入 `indexer` 时注册（默认不注册，需 `INDEX_ENABLED`）。
    """
    registry = ProcessorRegistry()
    registry.register(DownloadProcessor(store))
    if publisher is not None:
        registry.register(PublishEventProcessor(publisher))
    if transcriber is not None:
        from services.worker.transcribe_processor import TranscribeProcessor

        registry.register(TranscribeProcessor(store, transcriber))
    if analyzer is not None:
        registry.register(analyzer)
    if indexer is not None:
        registry.register(indexer)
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


def build_components(
    env: Optional[Dict[str, str]] = None, *, transcriber=None, analyzer=None, indexer=None
) -> WorkerComponents:
    """构建全部资源；**中途失败自动释放已创建资源**（engine / publisher）。"""
    session_factory, engine = session_factory_from_env(env)  # 缺 DATABASE_URL → 此步抛出、无资源泄漏
    publisher: Optional[EventPublisher] = None
    try:
        publisher = publisher_from_env(env)  # 缺 KAFKA_BOOTSTRAP → 抛出，下方释放 engine
        store = LocalFilesystemAudioStore(resolve_storage_root(env))
        effective_transcriber = transcriber if transcriber is not None else _build_transcriber(env)
        effective_analyzer = analyzer if analyzer is not None else _build_analyzer(env)
        effective_indexer = indexer if indexer is not None else _build_indexer(env)
        registry = build_default_registry(
            store=store,
            publisher=publisher,
            transcriber=effective_transcriber,
            analyzer=effective_analyzer,
            indexer=effective_indexer,
        )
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