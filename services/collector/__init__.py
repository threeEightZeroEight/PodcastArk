"""PodcastArk collector：RSS 采集的解析与标准化。

第一阶段为纯逻辑（解析 / 标准化 / 去重），不落库、不访问外部服务。
字段对齐契约 `packages/contracts/events/episode_discovered.json` 与 `episodes` 表。
"""