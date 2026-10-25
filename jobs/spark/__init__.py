"""离线 Spark 任务包（OP-013）。

- 各任务统一 CLI（规格书 §7）：`--input / --output / --run-id`。
- 任务核心逻辑为纯 Python（可离线测试）；仅 `spark_session()` 延迟导入 `pyspark`，
  未安装时不参与离线执行（本项目当前**未引入 pyspark 依赖**）。
"""