"""Phase 5 检索实验：跑真实检索评测并落结果，供 `GET /admin/experiments/search` 只读。

复用 `scripts/eval_search.py` 的评测逻辑（keyword / semantic / hybrid 三模式，小样本），
产出契约 `ExperimentSearchResponse` 形状的 JSON 到 `data/experiments/<experiment_id>.json`，
并写报告到 `docs/generated/experiments.md`。

用法：
  python scripts/run_search_experiment.py                       # 进程内 TestClient（需 ES_URL + EMBEDDING_PROVIDER=bge-m3）
  python scripts/run_search_experiment.py --api-url http://127.0.0.1:8000
  python scripts/run_search_experiment.py --top-k 10 --experiment-id search-demo-1

能力边界：三模式使用相同查询和完整片段标注，计算 nDCG@10；标注仅覆盖一个单集。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eval_search  # noqa: E402


def _modes_from_summary(summary: Dict[str, Dict]) -> List[Dict]:
    modes: List[Dict] = []
    for mode, stats in summary.items():
        modes.append(
            {
                "mode": mode,
                "recall_at_10": stats.get("recall@k"),
                "mrr": stats.get("mrr"),
                "ndcg": stats.get("ndcg@k"),
                "latency_ms": stats.get("avg_latency_ms"),
            }
        )
    return modes


def _write_report(payload: Dict, path: Path) -> None:
    lines = [
        f"# 检索实验报告：{payload['experiment_id']}",
        "",
        f"- query: {payload['query']}",
        f"- top_k: {payload['top_k']}",
        f"- created_at: {payload['created_at']}",
        f"- queries per mode: {payload.get('query_count')}",
        f"- labels SHA256: {payload.get('labels_sha256')}",
        "- latency: HTTP request elapsed time, including query encoding; ES took is kept separately in JSON results.",
        "",
        "| mode | recall@10 | MRR | nDCG | latency_ms |",
        "| --- | --- | --- | --- | --- |",
    ]
    for mode in payload["modes"]:
        lines.append(
            f"| {mode['mode']} | {mode['recall_at_10']} | {mode['mrr']} | "
            f"{mode['ndcg']} | {mode['latency_ms']} |"
        )
    lines.append("")
    lines.append("> 三种模式使用相同查询和标注。标注仅覆盖一个单集；未标注的其他单集命中可能相关，因此指标仅作回归对照。")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="run_search_experiment", description=__doc__)
    parser.add_argument("--queries", default=str(eval_search.DEFAULT_QUERIES))
    parser.add_argument("--api-url", default=os.environ.get("PODCASTARK_API_URL") or None)
    parser.add_argument("--top-k", type=int, default=10,
                        help="Dashboard contract reports Recall@10; must be 10")
    parser.add_argument("--experiment-id", default=None)
    args = parser.parse_args(argv)
    if args.top_k != 10:
        parser.error("the dashboard contract requires --top-k 10 for Recall@10")

    eval_search._load_env_file()
    os.environ.setdefault("ES_URL", "http://127.0.0.1:9200")

    data = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    get = eval_search._make_get(args.api_url)

    eval_search._validate_corpus_labels(get, data)
    results = eval_search._evaluate_all_modes(get, data, args.top_k)
    failures = [r for r in results if "error" in r]
    if failures:
        for row in failures:
            print(f"{row['id']} / {row['mode']}: {row['error']}", file=sys.stderr)
        return 1  # Never publish incomplete/fabricated comparison scores.
    summary = eval_search._summarize(results)

    experiment_id = args.experiment_id or f"search-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    payload = {
        "experiment_id": experiment_id,
        "query": data.get("_meta", {}).get("episode_id") or str(args.queries),
        "modes": _modes_from_summary(summary),
        "top_k": args.top_k,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "query_count": len(data["queries"]),
        "labels_sha256": hashlib.sha256(Path(args.queries).read_bytes()).hexdigest(),
        "latency_measurement": "request_elapsed_including_query_encoding",
        "label_scope": data.get("_meta", {}),
        "results": results,
        "summary": summary,
    }

    out_dir = REPO_ROOT / "data" / "experiments"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{experiment_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_report(payload, REPO_ROOT / "docs" / "generated" / "experiments.md")

    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
