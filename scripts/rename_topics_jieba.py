"""用 jieba 分词 + c-TF-IDF 重命名已发布主题（不改聚类分配、不重建 ES）。

为什么不用 2-gram：中文 2-gram 会切出“的时/們的/我觉/塔維”等碎片。jieba 按词切分后，
c-TF-IDF 能给出更可读的主题名（如“流感/疫苗/感染”“电影/恐怖/类型”）。ES 只存
`topic_ids`，主题名由 MySQL 读取，因此只更新 `topics.name` 即可。

用法：
    DATABASE_URL=mysql+pymysql://podcastark:podcastark@127.0.0.1:3307/podcastark \
      /home/acer/.venvs/podcastark/bin/python scripts/rename_topics_jieba.py \
      --release-id auto-20261108
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import jieba  # noqa: E402

from jobs.spark.topic_clustering import STOPWORDS  # noqa: E402

_PUNCT_RE = re.compile(r"^[\W_]+$", re.UNICODE)
_EXTRA_STOPWORDS = frozenset(
    {
        # 英文口语/缩写残片
        "re", "ve", "ll", "didn", "doesn", "isn", "aren", "wasn", "weren", "won",
        "couldn", "shouldn", "wouldn", "hasn", "haven", "hadn", "ain", "gonna",
        "wanna", "yeah", "okay", "right", "really", "just", "kind", "thing",
        "things", "people", "one", "some", "get", "going", "like", "actually",
        "because", "maybe", "stuff", "lot", "bit", "way", "time", "today",
        # 中文口语碎片
        "这个", "那个", "一个", "一种", "什么", "怎么", "就是", "其实", "然后",
        "所以", "但是", "如果", "因为", "可以", "没有", "不是", "还是", "很多",
        "有一", "我们", "你们", "他们", "自己", "觉得", "知道", "感觉", "可能",
        "应该", "需要", "东西", "事情", "问题", "时候", "这样", "那样", "现在",
    }
)


def words(text: str) -> list[str]:
    result = []
    for word in jieba.cut(text or ""):
        word = word.strip().lower()
        if not word or word in STOPWORDS or word in _EXTRA_STOPWORDS:
            continue
        if _PUNCT_RE.match(word):
            continue
        if word.isdigit():
            continue
        if len(word) == 1 and not word.isalpha():
            continue
        if len(word) > 1:
            result.append(word)
    return result


def counts(texts: list[str]) -> Counter:
    counter = Counter()
    for text in texts:
        counter.update(words(text))
    return counter


def top_keywords(
    cluster_counts: Counter, global_counts: Counter, top_n: int = 3
) -> list[str]:
    if not cluster_counts:
        return []
    total = sum(cluster_counts.values()) or 1
    corpus = sum(global_counts.values()) or 1
    scored = []
    for word, count in cluster_counts.items():
        tf = count / total
        idf = math.log(1.0 + corpus / max(global_counts.get(word, 1), 1))
        scored.append((tf * idf, count, word))
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [word for _score, _count, word in scored[:top_n]]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="jieba c-TF-IDF 重命名主题")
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

            all_texts = [text for values in texts_by_topic.values() for text in values]
            global_counts = counts(all_texts)
            cluster_counts = {topic.id: counts(texts_by_topic.get(topic.id, [])) for topic in topics}

            updated = 0
            for topic in topics:
                keywords = top_keywords(cluster_counts[topic.id], global_counts, args.top_n)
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