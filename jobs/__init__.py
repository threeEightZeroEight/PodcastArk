"""PodcastArk 离线任务包（Spark/批处理）。

目录结构对齐实现文档 §3（`jobs/spark/{clean_transcripts, topic_clustering,
trend_analysis, recommendation_features, index_builder}.py`）。
核心逻辑以**纯 Python**编写，便于离线测试；`spark-submit` 入口延迟导入 `pyspark`。
"""