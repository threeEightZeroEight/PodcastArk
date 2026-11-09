"""发布一个已 staging 的多领域主题 release（只切 MySQL 指针）。

用于按领域分批写入同一 release（`topic_clustering.py --append`）后的最后一步：

    python scripts/finalize_topic_release.py --release-id auto-20261108

发布后 ES 仍是旧索引，需再执行：

    python scripts/rebuild_es_from_active_release.py

该脚本不重建 ES、不回滚指针；校验失败时 release 保持 STAGING，读者不可见。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def _load_env() -> None:
    env_file = REPO / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="发布 staging 主题 release")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)

    _load_env()
    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL 未配置", file=sys.stderr)
        return 2

    from services.api.app.db.session import session_factory_from_env
    from services.api.app.db.topic_releases import (
        get_release,
        publish_release,
        validate_release,
    )

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    try:
        with session_factory() as session:
            release = get_release(session, args.release_id)
            if release is None:
                print(f"release {args.release_id} 不存在", file=sys.stderr)
                return 2
            validate_release(session, args.release_id)
            publish_release(session, args.release_id)
            session.commit()
        print(f"published release={args.release_id}")
        print("next: python scripts/rebuild_es_from_active_release.py")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())