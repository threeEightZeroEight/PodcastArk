"""用 DeepSeek/OpenAI 兼容 LLM 为主题生成可读标签（只改 topics.name，不重建 ES）。

c-TF-IDF 在口语转写文本上仍会产出“little/too/many”“的時/節節”这类碎片；本脚本采样
每个主题的若干片段，让 LLM 输出 2–6 个字的主题短语。ES 只存 topic_ids，主题名由 MySQL
读取，因此只需更新 topics.name。

用法（api 容器内，LLM_* 已由 compose 注入）：
    python scripts/rename_topics_llm.py --release-id auto-20261108 --dry-run
    python scripts/rename_topics_llm.py --release-id auto-20261108
    python scripts/rename_topics_llm.py --release-id auto-20261108 --limit 5
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

_LABEL_RE = re.compile(r"[《》“”\"'`]|^\s*[-*\d.、:：]+")
_BAD = ("抱歉", "无法", "不能", "不知道", "没有足够", "作为AI", "作为一个")


def clean_label(text: str) -> str:
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    line = _LABEL_RE.sub("", line).strip()
    line = line.split("：")[-1].split(":")[-1].strip()
    line = line.strip(" 　")
    return line[:30]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="LLM 主题命名")
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--per-topic", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个主题（调试用）")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL 未配置", file=sys.stderr)
        return 2

    from sqlalchemy import text

    from services.api.app.db.session import session_factory_from_env
    from services.worker.llm_provider import LLMError, provider_from_env

    llm = provider_from_env(os.environ)
    if llm is None:
        print("LLM 未配置（LLM_API_KEY 为空），跳过", file=sys.stderr)
        return 2

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    try:
        with session_factory() as session:
            topics = session.execute(
                text("SELECT id, name, domain FROM topics WHERE release_id=:r ORDER BY domain, id"),
                {"r": args.release_id},
            ).fetchall()
            if args.limit:
                topics = topics[: args.limit]
            updated = 0
            failed = 0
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
                snippets = [row.text[:260] for row in rows if row.text]
                if not snippets:
                    continue
                domain_cn = {"health": "健康", "film": "影视", "literature": "文学", "technology": "技术"}.get(
                    topic.domain or "", topic.domain or "综合"
                )
                body = "\n".join(f"{index + 1}. {snippet}" for index, snippet in enumerate(snippets))
                prompt = (
                    f"你是播客内容编辑。以下是「{domain_cn}」领域同一主题的播客片段。\n"
                    "请用一个 2 到 6 个字的中文短语概括它们的共同主题。\n"
                    "只输出短语本身，不要编号、不要引号、不要解释、不要输出“主题：”。\n\n"
                    f"片段：\n{body}"
                )
                try:
                    raw = llm.chat(
                        [{"role": "user", "content": prompt}],
                        temperature=0.0,
                        max_tokens=32,
                    )
                    label = clean_label(raw)
                except LLMError as exc:
                    failed += 1
                    print(f"LLM FAIL {topic.domain} {topic.id}: {exc}", file=sys.stderr)
                    time.sleep(0.5)
                    continue
                if not label or any(bad in label for bad in _BAD):
                    failed += 1
                    print(f"LLM BAD {topic.domain} {topic.id}: {raw!r}", file=sys.stderr)
                    continue
                print(f"{topic.domain}: {topic.name!r} -> {label!r}")
                if not args.dry_run:
                    session.execute(
                        text("UPDATE topics SET name=:n WHERE id=:id AND release_id=:r"),
                        {"n": label, "id": topic.id, "r": args.release_id},
                    )
                updated += 1
                time.sleep(0.15)
            if not args.dry_run:
                session.commit()
            print(f"SUMMARY updated={updated} failed={failed} total={len(topics)} dry_run={args.dry_run}")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())