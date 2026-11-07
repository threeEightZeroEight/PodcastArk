"""Import one processed episode JSON bundle without replacing an existing database."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from packages.contracts.episode_bundle import load_bundle
from services.api.app.db.session import session_factory_from_env
from services.indexer.episode_import import BundleConflictError, IndexSyncError, import_bundle
from services.worker.elasticsearch_index import ElasticsearchIndexClient
from sqlalchemy.exc import SQLAlchemyError


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="A 交付的单集 JSON 文件")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--es-url", default=os.environ.get("ES_URL", ""))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate-only", action="store_true", help="仅校验文件，不连接数据库或 ES")
    modes.add_argument("--dry-run", action="store_true", help="只读检查身份冲突和 ES 索引，不写数据")
    args = parser.parse_args(argv)
    engine = None
    try:
        bundle = load_bundle(args.bundle)
        if args.validate_only:
            result = {
                "ok": True, "mode": "validate-only", "episode_id": bundle.episode.id,
                "segments": len(bundle.segments), "embedding_model": bundle.embedding_model,
            }
        else:
            if not args.database_url or not args.es_url:
                raise ValueError("导入需要 DATABASE_URL 和 ES_URL（或对应命令行参数）")
            session_factory, engine = session_factory_from_env({"DATABASE_URL": args.database_url})
            try:
                index_client = ElasticsearchIndexClient(args.es_url)
            except ValueError:
                raise ValueError("ES_URL 格式不正确，请使用有效的 HTTP/HTTPS 地址") from None
            imported = import_bundle(
                bundle, session_factory, index_client, dry_run=args.dry_run,
            )
            result = {"ok": True, "mode": "dry-run" if args.dry_run else "import", **asdict(imported)}
    except BundleConflictError as exc:
        result = {"ok": False, "code": "bundle_conflict", "message": str(exc)}
    except IndexSyncError as exc:
        result = {"ok": False, "code": "index_sync_failed", "message": str(exc)}
    except SQLAlchemyError as exc:
        # DBAPI errors can embed credentials, SQL parameters and entire vectors.
        result = {
            "ok": False, "code": "database_error",
            "message": f"数据库操作失败（{type(exc).__name__}）；修复连接或迁移后可使用同一数据包重试",
        }
    except (ValueError, OSError) as exc:
        result = {"ok": False, "code": "invalid_bundle_or_config", "message": str(exc)}
    finally:
        if engine is not None:
            engine.dispose()
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
