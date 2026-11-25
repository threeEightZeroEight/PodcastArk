"""PodcastArk 端到端验收（**只读**、可重复执行）。

检查项：
1. MySQL 连通与迁移版本（`alembic_version`）；
2. Kafka 三态（`KAFKA_BOOTSTRAP`：disabled / unreachable / connected）；
3. Elasticsearch 健康 + `episode_index`/`segment_index` 别名文档数；
4. API（真实 HTTP 或 TestClient）：`/health`、`/episodes/{id}/segments`、`/search`（keyword）；
5. 已处理 episode 的转录/主题数据可读（segments 且有 topic_ids），且能检索命中。

用法：
    uv run python scripts/verify_e2e.py
    uv run python scripts/verify_e2e.py --episode ep_xxx --api-url http://127.0.0.1:8000
退出码：0=全部通过；1=存在失败项。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

DEFAULT_EPISODE = "ep_c9930a5f1fae674cde0072c13e2f4"  # Real Python EP000（已处理）
DEFAULT_ES_URL = "http://127.0.0.1:9200"
EXPECTED_MIGRATION = "0007_episode_artwork"


def _load_env() -> None:
    """载入仓库根 `.env`（项目不自动加载；仅为缺省值，不覆盖已有环境变量）。"""
    env_file = REPO / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _check_mysql() -> tuple[bool, str]:
    from sqlalchemy import text

    from services.api.app.db.session import session_factory_from_env

    try:
        session_factory, engine = session_factory_from_env(os.environ)
    except Exception as exc:  # noqa: BLE001
        return False, f"DATABASE_URL 缺失或不可用：{type(exc).__name__}"
    try:
        with session_factory() as session:
            database = session.execute(text("SELECT DATABASE()")).scalar()
            version = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if version != EXPECTED_MIGRATION:
            return False, f"迁移不匹配：{version}（期望 {EXPECTED_MIGRATION}）"
        return True, f"db={database} migration={version}"
    finally:
        engine.dispose()


def _check_kafka() -> tuple[bool, str]:
    bootstrap = (os.environ.get("KAFKA_BOOTSTRAP") or "").strip()
    if not bootstrap:
        return False, "KAFKA_BOOTSTRAP 未配置（disabled）"
    try:
        from confluent_kafka.admin import AdminClient
    except ImportError:
        return False, "confluent-kafka 未安装"
    try:
        admin = AdminClient({"bootstrap.servers": bootstrap, "socket.timeout.ms": 5000})
        topics = admin.list_topics(timeout=5).topics
        return True, f"connected（topics={len(topics)}）"
    except Exception as exc:  # noqa: BLE001
        return False, f"unreachable：{type(exc).__name__}"


def _check_es() -> tuple[bool, str]:
    url = (os.environ.get("ES_URL") or DEFAULT_ES_URL).strip()
    try:
        from elasticsearch import Elasticsearch
    except ImportError:
        return False, "elasticsearch 未安装"
    try:
        client = Elasticsearch(url, request_timeout=10)
        info = client.info()
        health = client.cluster.health()
        counts = {}
        for alias in ("episode_index", "segment_index"):
            try:
                client.indices.refresh(index=alias)
                counts[alias] = int(client.count(index=alias)["count"])
            except Exception:  # noqa: BLE001
                counts[alias] = None
        return True, f"version={info['version']['number']} health={health['status']} docs={counts}"
    except Exception as exc:  # noqa: BLE001
        return False, f"不可用：{type(exc).__name__}"


def _check_api(episode: str, api_url: str | None) -> tuple[bool, str]:
    os.environ.setdefault("ES_URL", DEFAULT_ES_URL)
    if api_url:
        import httpx

        base = api_url.rstrip("/")

        def get(path: str, **params):
            return httpx.get(f"{base}{path}", params=params or None, timeout=10).json()

        try:
            health = get("/health")
            segments = get(f"/episodes/{episode}/segments")
        except Exception as exc:  # noqa: BLE001
            return False, f"HTTP 调用失败：{type(exc).__name__}"
    else:
        try:
            from fastapi.testclient import TestClient

            from services.api.app import main as api_main

            client = TestClient(api_main.app)

            def get(path: str, **params):
                return client.get(path, params=params or None).json()

            health = get("/health")
            segments = get(f"/episodes/{episode}/segments")
        except Exception as exc:  # noqa: BLE001
            return False, f"TestClient 调用失败：{type(exc).__name__}"
    if health.get("status") != "ok":
        return False, f"/health={health}"
    if segments.get("count", 0) <= 0:
        return False, "segments 为空（该 episode 未处理或数据缺失）"
    first = segments["items"][0]
    if not first.get("topic_ids"):
        return False, "段落缺少 topic_ids（未完成 Spark 聚类发布？）"

    # 真实检索：用首个段落中一个英文词做 keyword 查询，命中数应 > 0。
    token = next(
        (m.group(0) for m in re.finditer(r"[A-Za-z]{4,}", first.get("text", "") or "")),
        None,
    )
    if not token:
        return False, "首个段落无可用英文检索词"
    search = get("/search", q=token, mode="keyword")
    if search.get("mode") != "keyword" or search.get("total", 0) <= 0:
        return False, f"/search 无命中：q={token!r} resp={ {k: search.get(k) for k in ('mode', 'total')} }"
    return True, (
        f"health=ok segments={segments['count']} active_release={segments.get('active_release')} "
        f"first_topic_ids={first['topic_ids']} search[q={token!r}]={search['total']}hits"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="PodcastArk 端到端只读验收")
    parser.add_argument("--episode", default=DEFAULT_EPISODE)
    parser.add_argument("--api-url", default=os.environ.get("PODCASTARK_API_URL"))
    args = parser.parse_args()

    _load_env()

    checks = [
        ("MySQL + 迁移", _check_mysql),
        ("Kafka", _check_kafka),
        ("Elasticsearch", _check_es),
        ("API + 已处理 episode", lambda: _check_api(args.episode, args.api_url)),
    ]
    failed = 0
    print(f"{'检查项':<24} {'结果':<6} 详情")
    print("-" * 96)
    for name, fn in checks:
        ok, detail = fn()
        failed += 0 if ok else 1
        print(f"{name:<24} {'PASS' if ok else 'FAIL':<6} {detail}")
    print("-" * 96)
    print("RESULT=" + ("ALL_PASS" if failed == 0 else f"{failed}_FAILED"))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
