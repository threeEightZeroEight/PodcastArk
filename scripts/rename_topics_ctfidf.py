"""用改进后的 c-TF-IDF + 繁体停用词重命名已发布主题（不改聚类分配、不重建 ES）。

背景：按领域聚类发布后，抽查发现部分主题名仍残留繁体虚词（一個/這個/那個/的一/是一/因為），
因为转写文本是繁体而旧停用词只覆盖简体。本脚本直接基于已落库的 `segment_topics` 采样文本
重新计算每个主题的 c-TF-IDF 关键词并更新 `topics.name`。ES 只存 `topic_ids`，主题名由
MySQL 读取，因此不需要重建索引。

用法（api 容器内）：
    python scripts/rename_topics_ctfidf.py --release-id auto-20261108
    python scripts/rename_topics_ctfidf.py --release-id auto-20261108 --dry-run
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="c-TF-IDF 重命名已发布主题")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--per-topic", type=int, default=200)
    parser.add_argument("--top-n", type=int, default=3)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL 未配置", file=sys.stderr)
        return 2

    from sqlalchemy import text

    from jobs.spark.topic_clustering import STOPWORDS, extract_keywords_ctfidf, token_counts
    from services.api.app.db.session import session_factory_from_env

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    try:
        with session_factory() as session:
            topics = session.execute(
                text("SELECT id, name, domain FROM topics WHERE release_id=:r ORDER BY domain, id"),
                {"r": args.release_id},
            ).fetchall()
            if not topics:
                print(f"release {args.release_id} 没有主题", file=sys.stderr)
                return 2

            texts_by_topic = {}
            for topic in topics:
                rows = session.execute(
                    text(
                        "SELECT s.text FROM segment_topics st "
                        "JOIN segments s ON s.id = st.segment_id "
                        "WHERE st.release_id=:r AND st.topic_id=:t AND s.text IS NOT NULL "
                        "LIMIT :n"
                    ),
                    {"r": args.release_id, "t": topic.id, "n": args.per_topic},
                ).fetchall()
                texts_by_topic[topic.id] = [row.text for row in rows]
                print(f"sample {topic.domain} {topic.id}: {len(rows)} texts", flush=True)

            # 全局计数用于 c-TF-IDF（同一 release 的所有采样文本）
            all_texts = [text for texts in texts_by_topic.values() for text in texts]
            global_counts = token_counts(all_texts, stopwords=STOPWORDS)

            updated = 0
            for topic in topics:
                texts = texts_by_topic.get(topic.id, [])
                keywords = extract_keywords_ctfidf(
                    texts,
                    global_counts=global_counts,
                    top_n=args.top_n,
                    stopwords=STOPWORDS,
                )
                if not keywords:
                    continue
                name = "/".join(keywords)
                if name == topic.name:
                    continue
                print(f"{topic.domain}: {topic.name!r} -> {name!r}")
                if not args.dry_run:
                    session.execute(
                        text("UPDATE topics SET name=:n WHERE id=:id AND release_id=:r"),
                        {"n": name, "id": topic.id, "r": args.release_id},
                    )
                updated += 1
            if not args.dry_run:
                session.commit()
            print(f"SUMMARY updated={updated} release={args.release_id} dry_run={args.dry_run}")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())