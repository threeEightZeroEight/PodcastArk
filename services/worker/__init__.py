"""PodcastArk 共享 Worker 运行时。

提供与具体业务无关的**任务执行骨架**：Processor 协议 + 注册表 + Runner
（领取/分派/执行/状态收尾/僵尸回收）。供后续 collector/transcriber/analyzer/indexer
的 Worker 复用。当前**不含**真实下载/转写/分析、Kafka 或调度器。
"""