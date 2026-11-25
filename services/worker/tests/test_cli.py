"""统一入口 `services.cli` 测试（离线：SQLite；不触真实 MySQL/网络）。"""
import logging
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from services import cli
from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker import main as worker_main
from services.worker.runner import WorkerRunner
from services.worker.runtime import WorkerRuntime
from services.worker.storage import LocalFilesystemAudioStore


def _sqlite_env(tmp_path, *, version="0007_episode_artwork", create_version_table=True):
    url = f"sqlite:///{tmp_path / 'cli.db'}"
    if create_version_table:
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": version})
        engine.dispose()
    return {"DATABASE_URL": url}


# ---- check ----

def test_check_missing_database_url(capsys):
    assert cli.cmd_check({}) == cli.EXIT_CONFIG
    out = capsys.readouterr().out
    assert "database_url=MISSING" in out and "check=FAILED" in out


def test_check_ok_on_migrated_sqlite(tmp_path, capsys):
    assert cli.cmd_check(_sqlite_env(tmp_path)) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "db=available" in out and "check=OK" in out


def test_check_migration_mismatch(tmp_path, capsys):
    env = _sqlite_env(tmp_path, version="0005_analyzer_tables")
    assert cli.cmd_check(env) == cli.EXIT_MIGRATION
    assert "迁移不匹配" in capsys.readouterr().out


# ---- health ----

def test_health_db_unavailable_when_version_table_missing(tmp_path, capsys):
    env = _sqlite_env(tmp_path, create_version_table=False)
    assert cli.cmd_health(env) == cli.EXIT_DB
    out = capsys.readouterr().out
    assert "process=alive" in out and "db=unavailable" in out and "health=UNHEALTHY" in out


def test_health_mismatch(tmp_path, capsys):
    env = _sqlite_env(tmp_path, version="0004_job_event_metadata")
    assert cli.cmd_health(env) == cli.EXIT_MIGRATION
    assert "migration=mismatch" in capsys.readouterr().out


def test_health_ok(tmp_path, capsys):
    assert cli.cmd_health(_sqlite_env(tmp_path)) == cli.EXIT_OK
    assert "health=HEALTHY" in capsys.readouterr().out


# ---- collect（仅验证配置缺失路径，不发网络请求）----

def test_collect_no_feeds_is_config_error(capsys):
    assert cli.cmd_collect({}) == cli.EXIT_CONFIG
    assert "未配置采集 Feed" in capsys.readouterr().out


# ---- 命令路由 ----

@pytest.mark.parametrize("command", ["check", "collect", "worker", "run", "health"])
def test_parser_routes_commands(command):
    args = cli.build_parser().parse_args([command])
    assert args.command == command


def test_parser_requires_command():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


# ---- 可选服务降级 / 日志 ----

def test_optional_publisher_none_when_kafka_unconfigured(caplog):
    with caplog.at_level(logging.WARNING):
        assert cli._optional_publisher({}) is None
    assert any("Kafka 未启用" in rec.message for rec in caplog.records)


def test_report_extras_disabled_by_default(capsys):
    cli._report_extras({})
    out = capsys.readouterr().out
    assert "kafka=disabled" in out and "elasticsearch=disabled" in out


def test_report_extras_es_enabled_with_client_installed(capsys):
    # elasticsearch 客户端已安装（OP-021）→ INDEX_ENABLED=true 报告 enabled
    cli._report_extras({"INDEX_ENABLED": "true"})
    assert "elasticsearch=enabled" in capsys.readouterr().out


# ---- Kafka 三态（disabled / unreachable / connected）----

def test_kafka_status_disabled_when_unconfigured():
    assert cli._kafka_status({}) == "disabled"


def test_kafka_status_connected(monkeypatch):
    import confluent_kafka.admin as admin_mod

    class _Admin:
        def __init__(self, conf):
            self.conf = conf

        def list_topics(self, timeout=None):
            return object()

    monkeypatch.setattr(cli, "_kafka_status", cli._kafka_status)  # no-op guard
    monkeypatch.setattr(admin_mod, "AdminClient", _Admin)
    assert cli._kafka_status({"KAFKA_BOOTSTRAP": "localhost:9092"}) == "connected"


def test_kafka_status_unreachable_when_list_topics_raises(monkeypatch):
    import confluent_kafka.admin as admin_mod

    class _Admin:
        def __init__(self, conf):
            pass

        def list_topics(self, timeout=None):
            raise RuntimeError("broker down")

    monkeypatch.setattr(admin_mod, "AdminClient", _Admin)
    assert cli._kafka_status({"KAFKA_BOOTSTRAP": "localhost:9092"}) == "unreachable"


def test_log_outcome_skips_no_task(caplog):
    class _Outcome:
        status = "no_task"
        job_id = None
        error = None

    with caplog.at_level(logging.INFO, logger="podcastark.cli"):
        cli._log_outcome(_Outcome())
    assert not any("job=" in rec.message for rec in caplog.records)


def test_log_outcome_reports_result(caplog):
    class _Outcome:
        status = "failed"
        job_id = "j1"
        error = "boom"

    with caplog.at_level(logging.INFO, logger="podcastark.cli"):
        cli._log_outcome(_Outcome())
    assert any("job=j1 status=failed error=boom" in rec.message for rec in caplog.records)

# ---- Kafka 未配置：PUBLISH_EVENT 不被领取（不空转/不刷屏）----

def test_registry_without_publisher_skips_publish_event(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    registry = worker_main.build_default_registry(store=store, publisher=None)
    assert registry.get(JobType.DOWNLOAD) is not None
    assert registry.get(JobType.PUBLISH_EVENT) is None  # Kafka 未启用 → 不注册、不领取


def test_run_once_ignores_unregistered_publish_event(tmp_path):
    url = f"sqlite:///{tmp_path / 'jobs.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf() as session:
        jobs.create_job(
            session,
            episode_id=None,
            job_type=JobType.PUBLISH_EVENT,
            event_type="EpisodeDiscovered",
            event_ref="x",
        )
        session.commit()

    store = LocalFilesystemAudioStore(tmp_path / "audio")
    registry = worker_main.build_default_registry(store=store, publisher=None)
    outcome = WorkerRunner(registry).run_once(sf)

    assert outcome.status == "no_task"  # 无可用类型 → 不忙等（Runner 直接 no_task）
    with sf() as session:
        pending = session.scalar(
            select(func.count()).select_from(ProcessingJob).where(
                ProcessingJob.status == JobStatus.PENDING
            )
        )
        assert pending == 1  # PUBLISH_EVENT 保持 PENDING，未被领取
    engine.dispose()


# ---- 资源关闭 / 优雅退出（离线，monkeypatch，不连真实库）----

class _FakeEngine:
    def __init__(self):
        self.disposed = 0

    def dispose(self):
        self.disposed += 1


class _FakePublisher:
    def __init__(self):
        self.closed = 0

    def publish(self, event):
        pass

    def close(self):
        self.closed += 1


class _FakeRuntime:
    created = 0
    ran = 0
    collector_seen = "unset"

    def __init__(self, runner, session_factory, **kwargs):
        _FakeRuntime.created += 1
        _FakeRuntime.collector_seen = kwargs.get("collector")

    def run(self):
        _FakeRuntime.ran += 1


def _patch_worker(monkeypatch, engine, *, publisher=None):
    monkeypatch.setattr(cli, "session_factory_from_env", lambda env: (lambda: None, engine))
    if publisher is None:
        def _raise(env):
            raise ValueError("KAFKA_BOOTSTRAP 未配置")

        monkeypatch.setattr(cli, "publisher_from_env", _raise)
    else:
        monkeypatch.setattr(cli, "publisher_from_env", lambda env: publisher)
    monkeypatch.setattr(cli.worker_main, "_build_transcriber", lambda env: None)
    monkeypatch.setattr(cli.worker_main, "_build_analyzer", lambda env: None)
    monkeypatch.setattr(cli.worker_main, "_build_indexer", lambda env: None)
    monkeypatch.setattr(cli.worker_main, "install_signal_handlers", lambda ev, logger_=None: None)
    monkeypatch.setattr(cli, "WorkerRuntime", _FakeRuntime)


def test_run_worker_disposes_engine_when_kafka_absent(monkeypatch):
    engine = _FakeEngine()
    _patch_worker(monkeypatch, engine, publisher=None)
    assert cli._run_worker({"DATABASE_URL": "sqlite://"}, with_collector=False) == cli.EXIT_OK
    assert engine.disposed == 1  # Engine 关闭
    assert _FakeRuntime.ran == 1  # 运行时已启动
    assert _FakeRuntime.collector_seen is None  # worker 模式不注入采集


def test_run_worker_closes_publisher_when_present(monkeypatch):
    engine = _FakeEngine()
    publisher = _FakePublisher()
    _patch_worker(monkeypatch, engine, publisher=publisher)
    assert cli._run_worker({"DATABASE_URL": "sqlite://"}, with_collector=False) == cli.EXIT_OK
    assert publisher.closed == 1 and engine.disposed == 1


def test_run_mode_injects_collector(monkeypatch):
    engine = _FakeEngine()
    _patch_worker(monkeypatch, engine, publisher=None)
    monkeypatch.setattr(cli.worker_main, "_build_collector", lambda env, sf: (lambda: None))
    assert cli._run_worker({"DATABASE_URL": "sqlite://"}, with_collector=True) == cli.EXIT_OK
    assert callable(_FakeRuntime.collector_seen)  # run 模式注入采集调度


def test_runtime_returns_immediately_when_stop_preset():
    calls = {"n": 0}

    class _Runner:
        def run_once(self, session_factory):
            calls["n"] += 1
            return SimpleNamespace(status="no_task", job_id=None, error=None)

    stop_event = threading.Event()
    stop_event.set()  # 模拟 Ctrl+C 已请求退出
    WorkerRuntime(_Runner(), lambda: None, stop_event=stop_event).run()
    assert calls["n"] == 0  # 已请求退出 → 不再领取任务，立即返回

# ---- HTTP 日志脱敏（不输出完整 URL/查询参数）----

def test_http_loggers_silenced_and_query_not_logged(caplog):
    saved = {name: logging.getLogger(name).level for name in cli._HTTP_LOGGERS}
    try:
        cli._configure_logging("INFO")
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
        with caplog.at_level(logging.INFO):
            logging.getLogger("httpx").info("GET https://x/audio.mp3?token=TOPSECRET")
        assert "TOPSECRET" not in caplog.text
        assert "https://x/audio.mp3" not in caplog.text
    finally:
        for name, level in saved.items():
            logging.getLogger(name).setLevel(level)
