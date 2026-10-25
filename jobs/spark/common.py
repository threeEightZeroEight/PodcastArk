"""离线 Spark 任务的共享入口与配置（OP-013）。

- 统一 CLI（规格书 §7）：`spark-submit jobs/spark/<task>.py --input ... --output ... --run-id ...`。
- `RunConfig` / `parse_args` / `validate_run_id`：纯 Python，不依赖 `pyspark`，可离线测试。
- `spark_session()`：**延迟导入** `pyspark`；未安装（本项目当前未引入该依赖）时抛
  `SparkUnavailableError`，不静默降级、不假装真实 Spark 已可用。
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class SparkConfigError(ValueError):
    """离线任务配置非法（缺参 / run-id 格式错误）。"""


class SparkUnavailableError(RuntimeError):
    """真实 Spark 运行环境不可用（`pyspark` 未安装 / 未获批）。"""


@dataclass(frozen=True, slots=True)
class RunConfig:
    """离线任务运行配置（对齐统一 CLI）。"""

    input_path: str
    output_path: str
    run_id: str


def validate_run_id(run_id: str) -> str:
    """校验 `run_id`（非空、仅字母/数字/下划线/连字符，如 `run_001`）。"""
    if not run_id or not _RUN_ID_RE.match(run_id):
        raise SparkConfigError(f"非法 run_id：{run_id!r}（应匹配 [A-Za-z0-9_-]+）")
    return run_id


def build_parser(prog: Optional[str] = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="PodcastArk Spark 离线任务")
    parser.add_argument("--input", required=True, help="输入路径（HDFS/本地）")
    parser.add_argument("--output", required=True, help="输出路径（HDFS/本地）")
    parser.add_argument("--run-id", required=True, dest="run_id", help="运行标识，如 run_001")
    return parser


def parse_args(argv: Optional[Sequence[str]] = None, *, prog: Optional[str] = None) -> RunConfig:
    """解析统一 CLI 参数为 `RunConfig`（缺参由 argparse 报错；run-id 由本函数校验）。"""
    namespace = build_parser(prog).parse_args(argv)
    return RunConfig(
        input_path=namespace.input,
        output_path=namespace.output,
        run_id=validate_run_id(namespace.run_id),
    )


def spark_session(app_name: str = "podcastark-spark"):
    """创建/获取 `SparkSession`（延迟导入 `pyspark`）。

    - `pyspark` 未安装 → `SparkUnavailableError`；
    - 无法启动运行环境（通常为缺少 Java/`JAVA_HOME`）→ 同样包装为 `SparkUnavailableError`（如实失败，不假装可用）。
    """
    try:
        from pyspark.sql import SparkSession
    except ImportError as exc:  # pragma: no cover - 依赖未安装路径
        raise SparkUnavailableError(
            "未安装 pyspark；真实 Spark 运行需另行批准新增依赖。"
        ) from exc
    try:
        return SparkSession.builder.appName(app_name).getOrCreate()
    except Exception as exc:  # noqa: BLE001 - 启动失败统一为可用性错误
        raise SparkUnavailableError(
            f"无法启动 Spark 运行环境（通常为缺少 Java/JAVA_HOME）：{exc}"
        ) from exc


def not_implemented(task: str, reason: str) -> NotImplementedError:
    """构造带**待决策原因**的未实现错误（供占位任务明确边界，避免发明业务规则）。"""
    return NotImplementedError(f"{task} 尚未实现：{reason}")