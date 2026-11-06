"""Restore a verified handover into the empty, isolated downstream Compose database."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from scripts.check_handover import check_handover

DATABASE = "podcastark_downstream"
MYSQL = (
    'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -upodcastark '
    '--binary-mode=1 --default-character-set=utf8mb4 --max-allowed-packet=128M '
    f'--database={DATABASE}'
)


def restore(directory: Path, compose: list[str], *, check_only: bool = False) -> None:
    report = check_handover(directory)
    if report["errors"]:
        raise ValueError("交接检查失败，请先运行 scripts/check_handover.py 查看详情。")
    query = "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()"
    result = subprocess.run(
        [*compose, "exec", "-T", "mysql", "sh", "-c", f'{MYSQL} --batch --skip-column-names -e "{query}"'],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.stdout.strip() != b"0":
        raise ValueError(f"{DATABASE} 已有表，拒绝覆盖；不会删除或清空现有数据。")
    print(f"交接校验通过，{DATABASE} 是空库。", flush=True)
    if check_only:
        return
    # An actual file descriptor preserves raw BLOB bytes on Windows too.
    with (directory / "podcastark.sql").open("rb") as dump:
        subprocess.run(
            [*compose, "exec", "-T", "mysql", "sh", "-c", MYSQL],
            stdin=dump, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
    print("MySQL 备份导入完成；ES 向量索引仍需重建。", flush=True)


def main(argv: list[str] | None = None) -> int:
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=REPO / "podcastark-handover")
    parser.add_argument("--docker", default="docker", help="Docker CLI executable path")
    parser.add_argument("--env-file", type=Path, default=REPO / "infra/downstream.env")
    parser.add_argument("--check-only", action="store_true", help="Validate files and require an empty database, without importing")
    args = parser.parse_args(argv)
    compose = [args.docker, "compose", "--env-file", str(args.env_file.resolve()),
               "-f", str(REPO / "infra/docker-compose.downstream.yml")]
    try:
        restore(args.directory.resolve(), compose, check_only=args.check_only)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else f"Docker/MySQL 操作失败（{type(exc).__name__}），请检查服务状态。"
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
