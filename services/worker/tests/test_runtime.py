"""Worker 生产运行时与入口的生命周期测试（离线：SQLite + 替身 + 可控时钟/等待）。

不依赖真实 MySQL / Kafka；真实 Broker 集成测试见 `test_kafka_integration.py`（无 `KAFKA_BOOTSTRAP` 时为 skipped）。
"""
import threading
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.session import (
    create_db_engine,
    make_session_factory,
    session_factory_from_env,
)
from services.api.app.db.state_machine import transition_episode
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.events import NoOpEventPublisher, publisher_from_env
from services.worker.main import (
    REPO_ROOT,
    WorkerComponents,
    build_components,
    build_default_registry,
    resolve_storage_root,
)
from services.worker.processors import ProcessorRegistry, ProcessorResult
from services.worker.runner import RequeueResult, RunOutcome, WorkerRunner
from services.worker.runtime import RuntimeConfig, WorkerRuntime
from services.worker.storage import LocalFilesystemAudioStore


def _session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


class _RecordingRunner:
    """可控 `run_once` 替身：按给定 outcome 序列返回；记录调用次数。"""

    def __init__(self, outcomes=None):
        self._outcomes = list(outcomes or [])
        self.calls = 0

    def run_once(self, session_factory, *, job_types=None):
        self.calls += 1
        if self._outcomes:
            return self._outcomes.pop(0)
        return RunOutcome(status="no_task")


# ---- DB session 工厂 ----

def test_session_factory_fail_fast_without_url():
    with pytest.raises(ValueError):
        session_factory_from_env({})
    with pytest.raises(ValueError):
        create_db_engine("")


def test_session_factory_from_env_sqlite():
    sf, engine = session_factory_from_env({"DATABASE_URL": "sqlite://"})
    try:
        Base.metadata.create_all(engine)
        with sf() as s:
            assert s.scalar(select(1)) == 1
    finally:
        engine.dispose()


def test_publisher_from_env_fail_fast_without_bootstrap():
    with pytest.raises(ValueError):
        publisher_from_env({})


# ---- 存储根解析（稳定基准 = 仓库根）----

def test_storage_root_relative_to_repo_root():
    assert resolve_storage_root({"AUDIO_STORAGE_ROOT": "data/audio"}) == (
        REPO_ROOT / "data" / "audio"
    ).resolve()
    assert resolve_storage_root({}) == (REPO_ROOT / "data" / "audio").resolve()
    assert resolve_storage_root({"AUDIO_STORAGE_ROOT": "/tmp/pa-audio"}) == Path(
        "/tmp/pa-audio"
    ).resolve()


# ---- 默认注册集 ----

def test_default_registry_only_download_and_publish_event():
    registry = build_default_registry(
        store=LocalFilesystemAudioStore("/tmp/pa-audio"), publisher=NoOpEventPublisher()
    )
    assert set(registry.registered_types()) == {JobType.DOWNLOAD, JobType.PUBLISH_EVENT}
    assert registry.get(JobType.TRANSCRIBE) is None  # 未实现真实 ASR → 默认不注册


# ---- 组件构建：初始化失败释放资源 / 正常关闭 ----

def test_build_components_releases_engine_on_init_failure(monkeypatch):
    import services.worker.main as main_mod

    disposed = {"n": 0}

    def _sf(env=None):
        engine = create_engine("sqlite://")
        original = engine.dispose

        def _d():
            disposed["n"] += 1
            return original()

        engine.dispose = _d
        return make_session_factory(engine), engine

    monkeypatch.setattr(main_mod, "session_factory_from_env", _sf)
    with pytest.raises(ValueError):  # 缺 KAFKA_BOOTSTRAP
        main_mod.build_components({})
    assert disposed["n"] == 1  # 初始化中途失败 → Engine 已释放


def test_build_components_success_and_close(monkeypatch, tmp_path):
    import services.worker.main as main_mod

    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: NoOpEventPublisher())
    components = main_mod.build_components(
        {"DATABASE_URL": "sqlite://", "AUDIO_STORAGE_ROOT": str(tmp_path / "audio")}
    )
    try:
        assert set(components.registry.registered_types()) == {
            JobType.DOWNLOAD,
            JobType.PUBLISH_EVENT,
        }
        assert components.store.root == (tmp_path / "audio").resolve()
    finally:
        components.close()


def test_components_close_releases_resources():
    class _Pub:
        def __init__(self):
            self.closed = 0

        def publish(self, event):
            pass

        def close(self):
            self.closed += 1

    class _Engine:
        def __init__(self):
            self.disposed = 0

        def dispose(self):
            self.disposed += 1

    pub, engine = _Pub(), _Engine()
    components = WorkerComponents(
        session_factory=_session_factory(),
        engine=engine,
        store=None,
        registry=None,
        runner=None,
        publisher=pub,
        config=RuntimeConfig(),
    )
    components.close()
    assert pub.closed == 1 and engine.disposed == 1


def test_noop_publisher_close_is_noop():
    assert NoOpEventPublisher().close() is None


# ---- 运行循环 ----

def test_run_loop_processes_task_then_stops():
    sf = _session_factory()
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1")
        transition_episode(s, s.get(Episode, "ep1"), EpisodeStatus.QUEUED)
        jobs.create_job(s, episode_id="ep1", job_type=JobType.DOWNLOAD)
        s.commit()

    class _OkProcessor:
        job_type = JobType.DOWNLOAD

        def run(self, context):
            return ProcessorResult(next_episode_status=EpisodeStatus.DOWNLOADING)

    registry = ProcessorRegistry()
    registry.register(_OkProcessor())
    stop = threading.Event()
    seen = {"n": 0}

    def _on_iteration(_outcome):
        seen["n"] += 1
        stop.set()

    WorkerRuntime(
        WorkerRunner(registry),
        sf,
        config=RuntimeConfig(),
        stop_event=stop,
        on_iteration=_on_iteration,
    ).run()

    with sf() as s:
        assert s.get(Episode, "ep1").status == EpisodeStatus.DOWNLOADING
        assert s.execute(select(ProcessingJob)).scalars().one().status == JobStatus.SUCCESS
    assert seen["n"] == 1


def test_idle_wait_used_when_no_task_no_busy_loop():
    runner = _RecordingRunner([RunOutcome(status="no_task")])
    waits = []
    stop = threading.Event()

    def _wait(timeout):
        waits.append(timeout)
        stop.set()  # 立即请求退出，避免循环
        return True

    WorkerRuntime(
        runner,
        _session_factory(),
        config=RuntimeConfig(idle_interval_seconds=1.5),
        stop_event=stop,
        wait=_wait,
    ).run()

    assert waits == [1.5]  # 使用配置的空闲间隔；单轮后即退出（无忙循环）
    assert runner.calls == 1


def test_run_loop_recovers_from_exception_with_interruptible_backoff():
    class _Boom:
        def __init__(self):
            self.calls = 0

        def run_once(self, session_factory, *, job_types=None):
            self.calls += 1
            raise RuntimeError("boom")

    runner = _Boom()
    waits = []
    stop = threading.Event()
    state = {"n": 0}

    def _wait(timeout):
        waits.append(timeout)
        state["n"] += 1
        if state["n"] >= 2:  # 第二次退避时请求退出
            stop.set()
            return True
        return False

    WorkerRuntime(
        runner,
        _session_factory(),
        config=RuntimeConfig(error_backoff_seconds=3.0),
        stop_event=stop,
        wait=_wait,
    ).run()  # 不得抛出

    assert runner.calls == 2  # 异常后继续（退避），未崩溃
    assert waits == [3.0, 3.0]  # 退避等待且可被退出信号打断


def test_stale_scan_is_throttled_not_every_iteration(monkeypatch):
    import services.worker.runtime as runtime_mod

    captured = []

    def _stub(session_factory, *, older_than_seconds, now=None, max_retries=3):
        captured.append(older_than_seconds)
        return RequeueResult(reclaimed=0)

    monkeypatch.setattr(runtime_mod, "requeue_stale_jobs", _stub)

    clock = {"t": 0.0}
    stop = threading.Event()
    state = {"n": 0}

    def _clock():
        return clock["t"]

    def _wait(timeout):
        clock["t"] += 1.0  # 每次空闲等待推进 1s
        state["n"] += 1
        if state["n"] >= 7:
            stop.set()
            return True
        return False

    runner = _RecordingRunner([RunOutcome(status="no_task")] * 20)
    WorkerRuntime(
        runner,
        _session_factory(),
        config=RuntimeConfig(idle_interval_seconds=1.0, stale_scan_interval_seconds=5.0),
        stop_event=stop,
        clock=_clock,
        wait=_wait,
    ).run()

    assert runner.calls == 7
    assert len(captured) == 2  # 起始 1 次 + 5s 触发 1 次，而非每轮 7 次
    assert all(value == 14400.0 for value in captured)  # 使用配置的 staleness 阈值（长节目放宽）

# ---- 采集调度钩子（OP-013）----

def test_collector_hook_throttled_not_every_iteration():
    calls = {"n": 0}

    def _collector():
        calls["n"] += 1

    clock = {"t": 0.0}
    stop = threading.Event()
    state = {"n": 0}

    def _clock():
        return clock["t"]

    def _wait(timeout):
        clock["t"] += 1.0
        state["n"] += 1
        if state["n"] >= 7:
            stop.set()
            return True
        return False

    runner = _RecordingRunner([RunOutcome(status="no_task")] * 20)
    WorkerRuntime(
        runner,
        _session_factory(),
        config=RuntimeConfig(
            idle_interval_seconds=1.0,
            stale_scan_interval_seconds=10 ** 9,
            collect_interval_seconds=5.0,
        ),
        stop_event=stop,
        clock=_clock,
        wait=_wait,
        collector=_collector,
    ).run()

    assert runner.calls == 7
    assert calls["n"] == 2  # 起始 1 次 + 5s 触发 1 次，而非每轮 7 次


def test_collector_exception_does_not_break_loop():
    calls = {"n": 0}

    def _collector():
        calls["n"] += 1
        raise RuntimeError("collect boom")

    stop = threading.Event()
    state = {"n": 0}

    def _wait(timeout):
        state["n"] += 1
        if state["n"] >= 2:
            stop.set()
            return True
        return False

    runner = _RecordingRunner([RunOutcome(status="no_task")] * 5)
    WorkerRuntime(
        runner,
        _session_factory(),
        config=RuntimeConfig(
            idle_interval_seconds=0.0,
            stale_scan_interval_seconds=10 ** 9,
            collect_interval_seconds=0.0,
        ),
        stop_event=stop,
        wait=_wait,
        collector=_collector,
    ).run()  # 不得抛出

    assert runner.calls == 2  # 采集异常未阻断任务轮询
    assert calls["n"] == 1  # 退出发生在第 2 轮空闲等待，故仅触发 1 次采集；关键是未抛异常


def test_build_components_collector_wiring(monkeypatch, tmp_path):
    import services.worker.main as main_mod

    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: NoOpEventPublisher())
    base = {"DATABASE_URL": "sqlite://", "AUDIO_STORAGE_ROOT": str(tmp_path / "audio")}

    without = main_mod.build_components(dict(base))
    try:
        assert without.collector is None  # 未配置 feed → 跳过采集
    finally:
        without.close()

    with_feeds = main_mod.build_components({**base, "COLLECTOR_FEEDS": "podA|https://x/a.xml"})
    try:
        assert callable(with_feeds.collector)
    finally:
        with_feeds.close()


def test_build_components_invalid_feed_config_fails_fast_and_releases_engine(monkeypatch, tmp_path):
    import services.worker.main as main_mod

    disposed = {"n": 0}

    def _sf(env=None):
        engine = create_engine("sqlite://")
        original = engine.dispose

        def _d():
            disposed["n"] += 1
            return original()

        engine.dispose = _d
        return make_session_factory(engine), engine

    monkeypatch.setattr(main_mod, "session_factory_from_env", _sf)
    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: NoOpEventPublisher())
    with pytest.raises(ValueError):  # FeedConfigError 为 ValueError 子类
        main_mod.build_components(
            {
                "DATABASE_URL": "sqlite://",
                "COLLECTOR_FEEDS_FILE": str(tmp_path / "missing_feeds.txt"),
            }
        )
    assert disposed["n"] == 1  # 初始化中途失败 → Engine 已释放

# ---- 真实转写装配（OP-014）----

def test_build_transcriber_disabled_returns_none():
    import services.worker.main as main_mod

    assert main_mod._build_transcriber({}) is None  # 未启用：不导入/不加载/不下载模型


def test_build_components_transcribe_disabled_registers_default(monkeypatch, tmp_path):
    import services.worker.main as main_mod

    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: NoOpEventPublisher())
    components = main_mod.build_components(
        {"DATABASE_URL": "sqlite://", "AUDIO_STORAGE_ROOT": str(tmp_path / "audio")}
    )
    try:
        assert set(components.registry.registered_types()) == {
            JobType.DOWNLOAD,
            JobType.PUBLISH_EVENT,
        }
    finally:
        components.close()


def test_build_components_registers_transcribe_when_enabled(monkeypatch, tmp_path):
    import services.worker.main as main_mod
    from services.worker.transcriber import FakeTranscriber

    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: NoOpEventPublisher())
    monkeypatch.setattr(main_mod, "_build_transcriber", lambda env=None: FakeTranscriber())
    components = main_mod.build_components(
        {
            "DATABASE_URL": "sqlite://",
            "AUDIO_STORAGE_ROOT": str(tmp_path / "audio"),
            "TRANSCRIBE_ENABLED": "true",
        }
    )
    try:
        assert JobType.TRANSCRIBE in set(components.registry.registered_types())
    finally:
        components.close()


def test_build_components_transcribe_init_failure_releases_resources(monkeypatch, tmp_path):
    import services.worker.main as main_mod

    disposed = {"n": 0}
    closed = {"n": 0}

    def _sf(env=None):
        engine = create_engine("sqlite://")
        original = engine.dispose

        def _d():
            disposed["n"] += 1
            return original()

        engine.dispose = _d
        return make_session_factory(engine), engine

    class _Pub(NoOpEventPublisher):
        def close(self):
            closed["n"] += 1

    def _boom(env=None):
        raise RuntimeError("model init failed")

    monkeypatch.setattr(main_mod, "session_factory_from_env", _sf)
    monkeypatch.setattr(main_mod, "publisher_from_env", lambda env=None: _Pub())
    monkeypatch.setattr(main_mod, "_build_transcriber", _boom)

    with pytest.raises(RuntimeError):
        main_mod.build_components(
            {"DATABASE_URL": "sqlite://", "TRANSCRIBE_ENABLED": "true"}
        )
    assert disposed["n"] == 1 and closed["n"] == 1  # 初始化失败 → 释放 Engine 与 Publisher

# ---- RuntimeConfig.from_env 默认值（缺省环境变量；回归 slots 描述符缺陷）----

def test_runtime_config_from_env_uses_numeric_defaults():
    cfg = RuntimeConfig.from_env({})
    assert isinstance(cfg.idle_interval_seconds, float)
    assert cfg.idle_interval_seconds == 2.0
    assert cfg.stale_scan_interval_seconds == 60.0
    assert cfg.staleness_seconds == 14400.0
    assert cfg.collect_interval_seconds == 900.0
    assert isinstance(cfg.max_retries, int)
    assert cfg.max_retries == jobs.MAX_RETRIES


def test_runtime_config_from_env_reads_overrides():
    cfg = RuntimeConfig.from_env(
        {
            "WORKER_IDLE_INTERVAL_SEC": "1.5",
            "WORKER_STALE_SCAN_INTERVAL_SEC": "10",
            "WORKER_STALENESS_SEC": "120",
            "COLLECTOR_INTERVAL_SEC": "30",
            "WORKER_MAX_RETRIES": "5",
        }
    )
    assert cfg.idle_interval_seconds == 1.5
    assert cfg.stale_scan_interval_seconds == 10.0
    assert cfg.staleness_seconds == 120.0
    assert cfg.collect_interval_seconds == 30.0
    assert cfg.max_retries == 5