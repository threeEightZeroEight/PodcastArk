"""迁移测试：从空库 upgrade 到 head，校验表/列/关键约束存在。"""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

REPO_ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_DIR = REPO_ROOT / "services" / "api" / "alembic"


def _upgrade(db_url: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def test_migration_creates_expected_schema(tmp_path):
    url = f"sqlite:///{tmp_path / 'test.db'}"
    _upgrade(url)
    insp = inspect(create_engine(url))
    tables = set(insp.get_table_names())
    assert {"podcasts", "episodes"} <= tables

    ep_cols = {c["name"] for c in insp.get_columns("episodes")}
    assert {
        "id", "podcast_id", "guid", "title", "audio_url", "duration_sec",
        "published_at", "status", "metadata_indexed_at", "full_indexed_at",
    } <= ep_cols

    pod_cols = {c["name"] for c in insp.get_columns("podcasts")}
    assert {
        "id", "title", "rss_url", "license_status", "allowed_for_processing",
    } <= pod_cols

    uqs = {tuple(u["column_names"]) for u in insp.get_unique_constraints("episodes")}
    assert ("podcast_id", "guid") in uqs

def test_migration_creates_processing_jobs(tmp_path):
    url = f"sqlite:///{tmp_path / 'jobs.db'}"
    _upgrade(url)
    insp = inspect(create_engine(url))
    assert "processing_jobs" in set(insp.get_table_names())

    cols = {c["name"] for c in insp.get_columns("processing_jobs")}
    assert {
        "id", "episode_id", "job_type", "status",
        "retry_count", "error", "started_at", "finished_at",
    } <= cols

def test_migration_creates_segments(tmp_path):
    url = f"sqlite:///{tmp_path / 'seg.db'}"
    _upgrade(url)
    insp = inspect(create_engine(url))
    assert "segments" in set(insp.get_table_names())
    cols = {c["name"] for c in insp.get_columns("segments")}
    assert {
        "id", "episode_id", "start_ms", "end_ms", "text",
        "language", "asr_confidence", "created_at",
    } <= cols


def test_migration_segments_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'seg2.db'}"
    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002_processing_jobs")
    insp = inspect(create_engine(url))
    assert "segments" not in set(insp.get_table_names())

def test_migration_creates_job_event_metadata(tmp_path):
    url = f"sqlite:///{tmp_path / 'evt.db'}"
    _upgrade(url)
    insp = inspect(create_engine(url))
    cols = {c["name"] for c in insp.get_columns("processing_jobs")}
    assert {"event_type", "event_ref"} <= cols
    uqs = {tuple(u["column_names"]) for u in insp.get_unique_constraints("processing_jobs")}
    assert ("event_type", "event_ref") in uqs


def test_migration_job_event_metadata_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'evt2.db'}"
    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0003_segments")
    insp = inspect(create_engine(url))
    cols = {c["name"] for c in insp.get_columns("processing_jobs")}
    assert "event_type" not in cols and "event_ref" not in cols