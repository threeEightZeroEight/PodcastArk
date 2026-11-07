"""Export one existing episode as JSON; never overwrite an existing file."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from packages.contracts.episode_bundle import MAX_BUNDLE_BYTES
from services.api.app.db.session import session_factory_from_env
from services.indexer.episode_export import export_bundle


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode_id", help="上游数据库中的单集 ID")
    parser.add_argument("--output", type=Path, required=True, help="新 JSON 文件路径（拒绝覆盖）")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = parser.parse_args(argv)
    if not args.database_url:
        print("导出失败：请设置 DATABASE_URL 或 --database-url", file=sys.stderr)
        return 2
    if args.output.exists():
        print("导出失败：输出文件已存在，请使用新路径", file=sys.stderr)
        return 2

    engine = None
    created = False
    try:
        session_factory, engine = session_factory_from_env({"DATABASE_URL": args.database_url})
        bundle = export_bundle(session_factory, args.episode_id)
        serialized = bundle.model_dump_json() + "\n"
        if len(serialized.encode("utf-8")) > MAX_BUNDLE_BYTES:
            raise ValueError("单集包超过 64 MiB 导入大小限制")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            created = True
            output.write(serialized)
    except ValueError as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        return 1
    except FileExistsError:
        print("导出失败：输出文件已存在，请使用新路径", file=sys.stderr)
        return 2
    except Exception as exc:
        if created:
            args.output.unlink(missing_ok=True)
        # SQLAlchemy exceptions can include database URLs, SQL, and parameters.
        print(f"导出失败（{type(exc).__name__}）；请检查数据库连接或输出路径", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    print(f"已导出 episode={bundle.episode.id} segments={len(bundle.segments)} output={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
