"""Read-only inspection of a PodcastArk handover directory (standard library only)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

EXPECTED_DIM = 1024
EXPECTED_MODEL = "BAAI/bge-m3"
REQUIRED_FILES = (
    "podcastark.sql",
    "episode_index.json",
    "segment_index.json",
    "episode_index_v1.mapping.json",
    "segment_index_v1.mapping.json",
)
REQUIRED_TABLES = {
    "alembic_version", "claims", "episodes", "podcasts", "processing_jobs",
    "segment_topics", "segments", "topic_active_release", "topic_releases",
    "topics", "vector_embeddings",
}
MAX_JSON_LINE_BYTES = 4 * 1024 * 1024
SQL_CHUNK_BYTES = 1024 * 1024
SQL_OVERLAP_BYTES = 512
SQL_PATTERNS = {
    "table": re.compile(rb"(?m)^CREATE TABLE `([A-Za-z0-9_]{1,64})` \("),
    "server_version": re.compile(rb"(?m)^-- Server version\s+([^\r\n]{1,80})\r?\n"),
    "migration": re.compile(
        rb"INSERT INTO `alembic_version` VALUES \('([A-Za-z0-9_]{1,64})'\);"
    ),
    "embedding": re.compile(
        rb"\('(?:SEGMENT|TOPIC)_[^'\\\r\n]{1,64}','[^'\\\r\n]{1,64}',"
        rb"'(SEGMENT|TOPIC)',([0-9]{1,5}),(?:'([^'\\\r\n]{1,64})'|NULL),"
        rb"(_binary '|0x)"
    ),
    "completed": re.compile(rb"(?m)^-- Dump completed on [^\r\n]{1,80}\r?\n"),
}
SQL_MARKERS = {
    "table": (b"CREATE TABLE `",),
    "server_version": (b"-- Server version",),
    "migration": (b"INSERT INTO `alembic_version`",),
    "embedding": (b"','SEGMENT',", b"','TOPIC',"),
    "completed": (b"-- Dump completed on ",),
}


@dataclass
class Findings:
    issues: list[dict] = field(default_factory=list)
    errors: int = 0
    warnings: int = 0

    def add(self, severity: str, code: str, message: str, **location) -> None:
        if severity == "error":
            self.errors += 1
        else:
            self.warnings += 1
        if len(self.issues) < 50:
            self.issues.append({"severity": severity, "code": code, "message": message, **location})


def _check_checksums(root: Path, findings: Findings) -> list[dict]:
    manifest = root / "SHA256SUMS.txt"
    try:
        lines = manifest.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        findings.add("error", "manifest_unreadable", "无法读取 SHA256SUMS.txt。")
        return []
    results = []
    seen = set()
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        match = re.fullmatch(r"([a-fA-F0-9]{64}) [ *](.+)", line)
        if not match:
            findings.add("error", "manifest_format", "校验清单行格式错误。", line=number)
            continue
        expected, name = match.groups()
        try:
            path = (root / name).resolve()
        except (OSError, ValueError):
            findings.add("error", "manifest_path", "校验清单包含无效路径。", line=number)
            continue
        if Path(name).is_absolute() or not path.is_relative_to(root):
            findings.add("error", "manifest_path", "校验清单路径超出交接目录。", line=number)
            continue
        if name in seen:
            findings.add("error", "manifest_duplicate", "校验清单有重复文件。", file=name)
            continue
        seen.add(name)
        try:
            with path.open("rb") as source:
                actual = hashlib.file_digest(source, "sha256").hexdigest()
        except OSError:
            findings.add("error", "file_unreadable", "无法读取交接文件。", file=name)
            results.append({"file": name, "matches": False})
            continue
        matches = actual == expected.lower()
        results.append({"file": name, "matches": matches, "sha256": actual})
        if not matches:
            findings.add("error", "checksum_mismatch", "SHA256 与交接清单不符。", file=name)
    for name in REQUIRED_FILES:
        if name not in seen:
            findings.add("error", "checksum_missing", "必要文件未列入 SHA256 清单。", file=name)
    return results


def _documents(path: Path, findings: Findings) -> Iterator[tuple[int, dict]]:
    try:
        with path.open("rb") as source:
            number = 0
            while line := source.readline(MAX_JSON_LINE_BYTES + 1):
                number += 1
                if len(line) > MAX_JSON_LINE_BYTES:
                    while not line.endswith(b"\n"):
                        line = source.readline(MAX_JSON_LINE_BYTES + 1)
                        if not line:
                            break
                    findings.add("error", "ndjson_line_too_large", "NDJSON 单条记录超过 4 MiB。", file=path.name, line=number)
                    continue
                if not line.strip():
                    continue
                try:
                    document = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeError, RecursionError):
                    findings.add("error", "invalid_ndjson", "记录不是有效 UTF-8 JSON。", file=path.name, line=number)
                    continue
                if not isinstance(document, dict) or not isinstance(document.get("_source"), dict):
                    findings.add("error", "invalid_source", "记录需要对象类型的 _source。", file=path.name, line=number)
                    continue
                yield number, document
    except OSError:
        findings.add("error", "file_unreadable", "无法读取索引文件。", file=path.name)


def _nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _check_index(root: Path, kind: str, findings: Findings, episodes: dict[str, str]) -> dict:
    name = f"{kind}_index.json"
    counts: Counter = Counter()
    podcasts: Counter = Counter()
    ids: set[str] = set()
    episode_ids: set[str] = set()
    id_field = f"{kind}_id"
    for number, document in _documents(root / name, findings):
        counts["documents"] += 1
        source = document["_source"]
        before = findings.errors
        required = {id_field, "episode_id", "podcast_id", "audio_url"}
        if kind == "segment":
            required.add("text")
        for field_name in sorted(required):
            if not _nonempty_string(source.get(field_name)):
                findings.add("error", "invalid_field", f"{field_name} 必须是非空字符串。", file=name, line=number)
        identity = source.get(id_field)
        episode_id = source.get("episode_id")
        podcast_id = source.get("podcast_id")
        if _nonempty_string(identity):
            if identity in ids:
                counts["duplicate_ids"] += 1
                findings.add("error", "duplicate_id", f"{id_field} 重复。", file=name, line=number)
            ids.add(identity)
            if document.get("_id") != identity:
                findings.add("error", "id_mismatch", f"_id 与 {id_field} 不一致。", file=name, line=number)
        if _nonempty_string(episode_id):
            episode_ids.add(episode_id)
        if _nonempty_string(podcast_id):
            podcasts[podcast_id] += 1
        counts["with_audio_url"] += _nonempty_string(source.get("audio_url"))
        topic_ids = source.get("topic_ids")
        counts["with_topic_ids"] += isinstance(topic_ids, list) and bool(topic_ids)
        if kind == "episode":
            if _nonempty_string(episode_id) and _nonempty_string(podcast_id):
                episodes.setdefault(episode_id, podcast_id)
        else:
            if _nonempty_string(episode_id):
                if episode_id not in episodes:
                    counts["orphan_segments"] += 1
                    findings.add("error", "orphan_segment", "片段对应的 episode 不在单集索引中。", file=name, line=number)
                elif podcast_id != episodes[episode_id]:
                    counts["podcast_mismatches"] += 1
                    findings.add("error", "podcast_mismatch", "片段与单集的 podcast_id 不一致。", file=name, line=number)
            start, end = source.get("start_ms"), source.get("end_ms")
            if type(start) is not int or type(end) is not int or start < 0 or end < start:
                findings.add("error", "invalid_timestamp", "start_ms/end_ms 需要满足 0 <= start_ms <= end_ms 的整数。", file=name, line=number)
            if "text_vector" not in source:
                counts["vectors_missing"] += 1
            else:
                counts["vectors_present"] += 1
                vector = source["text_vector"]
                valid = (
                    isinstance(vector, list) and len(vector) == EXPECTED_DIM
                    and all(_finite_number(value) for value in vector)
                    and any(value != 0 for value in vector)
                )
                if valid:
                    counts["vectors_valid"] += 1
                else:
                    findings.add("error", "invalid_vector", "text_vector 需要 1024 个有限数值，且不能为全零向量。", file=name, line=number)
        counts["invalid_documents"] += findings.errors > before
    if not counts["documents"]:
        findings.add("error", "empty_index", "索引没有可读取的文档。", file=name)
    result = {
        key: counts[key] for key in (
            "documents", "invalid_documents", "duplicate_ids", "with_audio_url", "with_topic_ids"
        )
    }
    result.update(unique_ids=len(ids), unique_episodes=len(episode_ids), podcasts=dict(sorted(podcasts.items())))
    if kind == "segment":
        result.update({key: counts[key] for key in (
            "orphan_segments", "podcast_mismatches", "vectors_missing", "vectors_present", "vectors_valid"
        )})
        result["vector_coverage"] = counts["vectors_valid"] / counts["documents"] if counts["documents"] else 0.0
    return result


def _check_mapping(root: Path, kind: str, findings: Findings) -> dict:
    name = f"{kind}_index_v1.mapping.json"
    try:
        with (root / name).open("rb") as source:
            raw = source.read(MAX_JSON_LINE_BYTES + 1)
        if len(raw) > MAX_JSON_LINE_BYTES:
            raise ValueError("oversized mapping")
        data = json.loads(raw)
        properties = data[f"{kind}_index_v1"]["mappings"]["properties"]
        if not isinstance(properties, dict):
            raise ValueError("invalid properties")
        if kind == "episode":
            return {"title_analyzer": properties.get("title", {}).get("analyzer")}
        vector = properties.get("text_vector", {})
        if vector.get("type") != "dense_vector" or vector.get("dims") != EXPECTED_DIM:
            findings.add("error", "mapping_vector", "片段 mapping 必须声明 1024 维 dense_vector。", file=name)
        text = properties.get("text", {})
        return {"vector_dims": vector.get("dims"), "text_analyzer": text.get("analyzer"), "search_analyzer": text.get("search_analyzer")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        findings.add("error", "invalid_mapping", "mapping 文件无法读取或结构错误。", file=name)
        return {}


def _check_sql(root: Path, findings: Findings) -> dict:
    tables = set()
    embeddings: Counter = Counter()
    result = {"inspection": "binary_metadata_scan", "server_version": None, "migration": None, "dump_completed": False}
    try:
        with (root / "podcastark.sql").open("rb") as source:
            tail = b""
            total = 0
            while chunk := source.read(SQL_CHUNK_BYTES):
                if total == 0 and not chunk.startswith(b"-- MySQL dump"):
                    findings.add("error", "sql_header", "SQL 文件没有预期的 mysqldump 文件头。", file="podcastark.sql")
                data = tail + chunk
                offset = total - len(tail)
                for kind, pattern in SQL_PATTERNS.items():
                    if not any(marker in data for marker in SQL_MARKERS[kind]):
                        continue
                    for match in pattern.finditer(data):
                        if offset + match.end() <= total:
                            continue
                        if kind == "table":
                            tables.add(match[1].decode("ascii"))
                        elif kind == "embedding":
                            embeddings[(match[1].decode("ascii"), int(match[2]), (match[3] or b"NULL").decode("utf-8", errors="replace"))] += 1
                        elif kind == "completed":
                            result["dump_completed"] = True
                        else:
                            result[kind] = match[1].decode("ascii", errors="replace")
                total += len(chunk)
                tail = data[-SQL_OVERLAP_BYTES:]
            result["bytes_scanned"] = total
    except OSError:
        findings.add("error", "file_unreadable", "无法读取 SQL 文件。", file="podcastark.sql")
    result["tables"] = sorted(tables)
    result["embedding_metadata"] = [
        {"kind": kind, "dim": dim, "model": model, "records_matched": count}
        for (kind, dim, model), count in sorted(embeddings.items())
    ]
    missing = sorted(REQUIRED_TABLES - tables)
    if missing:
        findings.add("error", "sql_tables_missing", "SQL 缺少必要建表语句：" + ", ".join(missing), file="podcastark.sql")
    if not result["dump_completed"]:
        findings.add("error", "sql_incomplete", "未找到 mysqldump 完成标记，请检查是否截断。", file="podcastark.sql")
    segment_models = [(dim, model) for kind, dim, model in embeddings if kind == "SEGMENT"]
    if not segment_models:
        findings.add("warning", "sql_vectors_unverified", "没有匹配到支持格式的 SEGMENT 向量元数据；这不等于数据库没有向量。", file="podcastark.sql")
    elif any(dim != EXPECTED_DIM or model != EXPECTED_MODEL for dim, model in segment_models):
        findings.add("error", "sql_embedding_model", "SQL 段落向量模型/维度与 BAAI/bge-m3、1024 维不一致。", file="podcastark.sql")
    return result


def check_handover(directory: Path, *, require_vectors: bool = False) -> dict:
    root = directory.resolve()
    findings = Findings()
    report = {"schema_version": 1, "require_vectors": require_vectors}
    if not root.is_dir():
        findings.add("error", "directory_missing", "交接目录不存在。")
    else:
        report["checksums"] = _check_checksums(root, findings)
        episode_podcasts: dict[str, str] = {}
        report["episode_index"] = _check_index(root, "episode", findings, episode_podcasts)
        segments = report["segment_index"] = _check_index(root, "segment", findings, episode_podcasts)
        report["mappings"] = {kind: _check_mapping(root, kind, findings) for kind in ("episode", "segment")}
        report["sql"] = _check_sql(root, findings)
        if segments["vectors_missing"]:
            message = (
                "ES 导出未包含全部 text_vector；这是仅能完整恢复 keyword 的快照。"
                "semantic/hybrid 需导入 MySQL 后运行 scripts/rebuild_es_from_active_release.py 恢复已有向量，"
                "API 查询仍需同款 BGE-M3 模型。"
            )
            findings.add("error" if require_vectors else "warning", "vectors_missing", message, file="segment_index.json")
        if len(episode_podcasts) and len(set(episode_podcasts.values())) < 2:
            findings.add("warning", "single_podcast", "只有一个 podcast，不能用这批数据验收跨播客证据对比。")
    report.update(
        status="error" if findings.errors else "warning" if findings.warnings else "ok",
        errors=findings.errors,
        warnings=findings.warnings,
        issues=findings.issues,
        suppressed_issues=findings.errors + findings.warnings - len(findings.issues),
    )
    return report


def main(argv: list[str] | None = None) -> int:
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="只读检查交接数据；JSON 输出到 stdout，摘要输出到 stderr。")
    parser.add_argument("directory", nargs="?", type=Path, default=Path("podcastark-handover"))
    parser.add_argument("--require-vectors", action="store_true", help="ES 导出缺少向量时也以失败退出。")
    args = parser.parse_args(argv)
    report = check_handover(args.directory, require_vectors=args.require_vectors)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"交接检查：{report['status']}；错误 {report['errors']}，提示 {report['warnings']}。", file=sys.stderr)
    for key in ("episode_index", "segment_index"):
        if key in report:
            counts = report[key]
            print(f"{key}: {counts['documents']} 文档，{len(counts['podcasts'])} 个 podcast。", file=sys.stderr)
    if "segment_index" in report:
        counts = report["segment_index"]
        print(f"有效 1024 维向量：{counts['vectors_valid']}/{counts['documents']}；缺失 {counts['vectors_missing']}。", file=sys.stderr)
    for issue in report["issues"]:
        print(f"[{issue['severity']}] {issue['message']}", file=sys.stderr)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
