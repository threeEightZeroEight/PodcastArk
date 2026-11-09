"""按清单选择性导入播客单集（上游 A 使用）。

背景：`POST /feeds` 会采集整个 feed 并为**所有**单集建 DOWNLOAD 任务。第二批扩展
只处理人工选定的少量单集，因此本脚本：

1. 抓取 RSS、写入播客元数据（含 `category` 领域标签与授权标志）；
2. 只把清单中标题匹配的单集写入 `episodes`，**其余条目不落库、不建任务**；
3. 只为匹配到的单集创建 DOWNLOAD / EpisodeDiscovered 任务。

用法（WSL，仓库根目录）：
    DATABASE_URL=mysql+pymysql://podcastark:podcastark@127.0.0.1:3307/podcastark \
    .venv/bin/python scripts/import_selected_episodes.py \
        --manifest scripts/manifests/batch2_domains.json

    # 只检查标题匹配，不写库
    .venv/bin/python scripts/import_selected_episodes.py --dry-run

退出码：0=全部匹配并导入；1=存在未匹配标题或抓取失败。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from services.collector.feed_meta import extract_feed_metadata  # noqa: E402
from services.collector.fetcher import HttpFeedFetcher  # noqa: E402
from services.collector.normalize import normalize_feed  # noqa: E402
from services.collector.rss import parse_feed  # noqa: E402

_TOKEN_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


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


def normalize_title(value: str) -> str:
    return _TOKEN_RE.sub("", (value or "").lower())


def match_episode(titles: List[str], wanted: str) -> Optional[int]:
    """在标题池中定位清单标题；优先精确归一化匹配，否则取包含关系里长度最接近的。"""
    target = normalize_title(wanted)
    if not target:
        return None
    exact = [index for index, title in enumerate(titles) if normalize_title(title) == target]
    if exact:
        return exact[0]
    contains = [
        index
        for index, title in enumerate(titles)
        if target in normalize_title(title) or normalize_title(title) in target
    ]
    if not contains:
        return None
    contains.sort(key=lambda index: abs(len(normalize_title(titles[index])) - len(target)))
    return contains[0]


def import_manifest(
    manifest: Dict,
    *,
    database_url: str,
    dry_run: bool,
    feed_cache_dir: Optional[str] = None,
) -> int:
    from services.api.app.db.repository import (
        get_or_create_episode_with_status,
        upsert_podcast_metadata,
    )
    from services.api.app.db.session import session_factory_from_env
    from services.api.app.db.state_machine import handoff_discovered_episodes
    from services.api.app.models.episode import EpisodeStatus
    from sqlalchemy import text

    cache_dir = Path(feed_cache_dir) if feed_cache_dir else None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
    fetcher = HttpFeedFetcher(
        read_timeout=40.0,
        connect_timeout=15.0,
        user_agent="Mozilla/5.0 PodcastArkCollector/0.1",
    )
    session_factory = None
    engine = None
    if not dry_run:
        session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})

    total_wanted = 0
    total_matched = 0
    total_new = 0
    total_jobs = 0
    failures = 0
    try:
        for entry in manifest.get("podcasts") or []:
            podcast_id = str(entry.get("podcast_id") or "").strip()
            rss_url = str(entry.get("rss_url") or "").strip()
            category = str(entry.get("category") or "").strip() or None
            wanted = [str(item) for item in (entry.get("episodes") or [])]
            label = entry.get("title") or podcast_id
            total_wanted += len(wanted)
            print(f"\n== {label} ({category}) ==")
            if not podcast_id or not rss_url:
                print("  !! podcast_id / rss_url 缺失")
                failures += 1
                continue
            try:
                cache_file = cache_dir / f"{podcast_id}.xml" if cache_dir else None
                if cache_file is not None and cache_file.exists():
                    content = cache_file.read_bytes()
                else:
                    content = fetcher.fetch(rss_url)
                    if cache_file is not None:
                        cache_file.write_bytes(content)
                parsed = parse_feed(content)
                feed_meta = extract_feed_metadata(parsed, rss_url=rss_url)
                normalized = normalize_feed(content, podcast_id=podcast_id).episodes
            except Exception as exc:  # noqa: BLE001
                print(f"  !! 抓取/解析失败：{type(exc).__name__}: {exc}")
                failures += 1
                continue

            titles = [episode.title for episode in normalized]
            matched_indices: List[int] = []
            for wanted_title in wanted:
                index = match_episode(titles, wanted_title)
                if index is None:
                    print(f"  -- NOT FOUND: {wanted_title[:80]}")
                    failures += 1
                    continue
                if index not in matched_indices:
                    matched_indices.append(index)
                else:
                    print(f"  -- 重复标题（已匹配）：{wanted_title[:60]}")
                    failures += 1

            print(f"  entries={len(normalized)} matched={len(matched_indices)}/{len(wanted)}")
            total_matched += len(matched_indices)
            if dry_run:
                for index in matched_indices:
                    print(f"    OK {normalized[index].title[:80]} | audio={bool(normalized[index].audio_url)}")
                continue

            assert session_factory is not None
            with session_factory() as session:
                existing_id = session.execute(
                    text("SELECT id FROM podcasts WHERE rss_url = :u"), {"u": rss_url}
                ).scalar()
                effective_id = str(existing_id or podcast_id)
                if existing_id and effective_id != podcast_id:
                    print(f"  !! 该 RSS 已归属 {effective_id}，复用该 podcast_id")
                podcast = upsert_podcast_metadata(
                    session,
                    podcast_id=effective_id,

                    category=category,
                    **feed_meta,
                )
                podcast.allowed_for_processing = bool(entry.get("authorized", True))
                if category:
                    podcast.category = category

                created = 0
                for index in matched_indices:
                    episode = normalized[index]
                    _, is_new = get_or_create_episode_with_status(
                        session,
                        episode_id=episode.episode_id,
                        podcast_id=effective_id,
                        guid=episode.guid,
                        title=episode.title or None,
                        audio_url=episode.audio_url,
                        published_at=episode.published_at,
                        duration_sec=episode.duration_sec,
                        status=EpisodeStatus.DISCOVERED,
                    )
                    if is_new:
                        created += 1
                handoff = handoff_discovered_episodes(session, podcast_id=effective_id)
                session.commit()
                total_new += created
                total_jobs += handoff.new_jobs
                print(
                    f"  imported podcast={effective_id} new_episodes={created} "
                    f"jobs={handoff.new_jobs} events={handoff.event_jobs}"
                )
    finally:
        if engine is not None:
            engine.dispose()

    print(
        f"\nSUMMARY wanted={total_wanted} matched={total_matched} "
        f"new_episodes={total_new} jobs={total_jobs} failures={failures}"
    )
    return 0 if failures == 0 else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="按清单选择性导入播客单集")
    parser.add_argument(
        "--manifest",
        default=str(REPO / "scripts/manifests/batch2_domains.json"),
        help="导入清单 JSON 路径",
    )
    parser.add_argument("--database-url", default=None, help="覆盖 DATABASE_URL")
    parser.add_argument("--dry-run", action="store_true", help="只检查标题匹配，不写库")
    parser.add_argument(
        "--feed-cache-dir",
        default=None,
        help="RSS 缓存目录；已存在同名 XML 时直接读取（便于离线/容器内导入）",
    )
    args = parser.parse_args(argv)

    _load_env()
    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not args.dry_run and not database_url:
        print("DATABASE_URL 未配置（可用 --database-url 或环境变量）", file=sys.stderr)
        return 2

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    return import_manifest(
        manifest,
        database_url=database_url,
        dry_run=args.dry_run,
        feed_cache_dir=args.feed_cache_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())