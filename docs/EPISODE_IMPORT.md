# 单集数据包交接

A 在上游完成转写与 BGE-M3 向量计算后，可以只导出一集 JSON 给 B。B 将它追加到现有数据库并同步搜索索引；不需要重新采集、转写或计算向量，也不会用全库 SQL dump 覆盖现有数据。

## A：导出并传包

在仓库根目录使用项目 Python 环境，设置上游 `DATABASE_URL` 后执行：

```powershell
python scripts/export_episode_bundle.py EPISODE_ID --output data/incoming/batch-001/episode.json
```

也可传入 `--database-url`。导出只读 MySQL，不要求单集已经处于 `INDEXED` 状态；该集每个片段都必须有 `BAAI/bge-m3` 的 1024 维向量。缺失向量、模型不符或无效数据会拒绝导出。输出文件已存在时拒绝覆盖，重新导出请用新路径。

将生成的 `episode.json` 传给 B。包内含播客元数据、单集元数据、带时间戳的转写原文和现有向量；不含数据库密码、音频文件、主题、观点或章节。RSS 和音频来源地址必须为 HTTP/HTTPS；无时区的数据库发布时间按 UTC 导出。仅交接有权处理和使用的数据，音频回听仍取决于来源地址的实际可访问性。

## B：追加导入

把文件放在 `data/incoming/batch-001/episode.json`，此目录已被 Git 忽略。沿用 B 环境的 `DATABASE_URL` 和 `ES_URL`（运行前需设置为环境变量，也可用命令行参数传入），执行：

```powershell
python scripts/import_episode_bundle.py data/incoming/batch-001/episode.json
```

目标数据库须已完成项目迁移，ES 须已有 `episode_index`、`segment_index` 及其 IK/1024 维映射；当前下游恢复环境已按此方式准备。命令会先验证文件、已有数据身份和索引是否存在，错误时不会覆盖旧数据。

导入按原始 ID 追加节目、片段与向量，并更新这集的 ES 文档。同一播客 ID 已存在时只核对 RSS 身份，保留 B 环境中的播客元数据；既有单集若与包内内容冲突则拒绝覆盖。首版不支持通过导入替换旧转写。

命令成功时返回 `ok=true`、`indexed=true`；ES 写入并刷新成功后才将数据库中的单集标记为 `INDEXED`。重复导入相同包时返回 `created=false`，不会增加重复记录。`--dry-run` 中的 `created` 表示实际导入时是否会新增单集，预检本身不写入。

数据包字段的可执行定义见 [`episode_bundle.py`](../packages/contracts/episode_bundle.py)，结构规范见 [`episode_bundle.schema.json`](../packages/contracts/episode_bundle.schema.json)。`schema_version=1`、`embedding_model=BAAI/bge-m3`、`embedding_dim=1024` 必须显式携带。片段 `vector` 是 1024 个有限 float32 数值组成的数组，整体不可为零；原文保留空白与换行，时间统一为原音频的整数毫秒。若上游只处理音频的一部分，须先补回原音频的时间偏移。不要在完整单集尚未交付时，使用同一 ID 反复追加不同的片段集合。

MySQL 与 ES 不属于同一原子事务。若 ES 写入失败，已落库的数据保留；修复 ES 后重跑同一条命令可继续完成索引。主题、趋势、观点和章节不在此包范围内，主题由后续 Spark 发布流程补充。全库恢复仍使用原有 [DOWNSTREAM.md](./DOWNSTREAM.md) 流程，用于恢复独立环境；它与日常单集追加交接是不同用途。

## 可选：只校验、不导入

`--validate-only` 只验证文件格式，不连接任何服务；`--dry-run` 进一步只读检查数据库身份冲突和 ES 索引，均不写入：

```powershell
python scripts/import_episode_bundle.py data/incoming/batch-001/episode.json --validate-only
python scripts/import_episode_bundle.py data/incoming/batch-001/episode.json --dry-run
```
