# 下游交接数据检查与恢复

`podcastark-handover/` 是离线备份。成员 B 仍需运行 MySQL、Elasticsearch + IK、API 和前端；已有数据的恢复不需要采集、Whisper、Kafka 或 Spark 进程。语义查询还需要与已有文档向量一致的 BGE-M3 查询模型。

## 只读检查

在仓库根目录执行，脚本只用 Python 标准库，不连接数据库或修改文件：

```powershell
python scripts/check_handover.py podcastark-handover
python scripts/check_handover.py podcastark-handover --require-vectors
```

机器可读 JSON 写到 stdout，人可读摘要写到 stderr。退出码 `0` 表示未发现错误（可能有提示），`1` 表示校验失败，`2` 表示命令参数错误。可将 stdout 保存为检查报告；不要把报告与巨型数据文件作为代码提交。

检查包含 SHA256、NDJSON 格式、重复 ID、片段与单集的关联、时间戳、1024 维有限非零向量覆盖率及 mapping。SQL 按二进制块扫描文件头、建表语句、迁移版本和已支持格式的向量元数据，不解析整个 SQL，也不把整个 dump 放进内存。`embedding_metadata.records_matched` 是扫描匹配数量，不是连接数据库执行 `COUNT(*)` 的结果；扫描不验证 BLOB 内容。

本次交接的 **366 条单集、373,037 条片段**来自 **10 个播客 / 4 个领域**（technology、health、film、literature）。ES JSON 没有 `text_vector`，而 SQL 包含 `BAAI/bge-m3`、1024 维的段落向量。默认检查把缺少向量报告为提示，明确该 JSON 只能完整恢复 keyword 检索；`--require-vectors` 将其视为错误。文件校验成功也不能证明线上服务已恢复。

## 保持原始字节导入 MySQL

使用独立下游 Compose 时，推荐在 MySQL 健康启动后直接执行：

```powershell
python scripts/restore_downstream.py --check-only
python scripts/restore_downstream.py
```

工具先校验交接文件，再检查 `podcastark_downstream` 是否为空，最后按二进制文件描述符导入。只要已有任何表就拒绝执行，不提供覆盖开关。Docker 不在 PATH 时使用 `--docker` 指定可执行文件。导入中断留下的部分数据需要另行检查，不会自动清理。

SQL 含原始二进制 BLOB，也含 `DROP TABLE`。选择新的、空的专用数据库，避免覆盖已有数据。不要使用 `Get-Content | mysql`，这会把二进制 dump 当文本转码。

下面示例使用本机 MySQL 客户端。先通过 `mysql_config_editor` 配置本机连接（密码由客户端交互读取，不写入脚本），并创建独立数据库：

```powershell
mysql_config_editor set --login-path=podcastark-restore --host=127.0.0.1 --port=3307 --user=<user> --password
mysql --login-path=podcastark-restore -e "CREATE DATABASE podcastark_restore CHARACTER SET utf8mb4;"
```

再将以 `rb` 打开的文件直接作为客户端 stdin。此命令会实际导入，检查脚本不会替你执行它：

```powershell
@'
from pathlib import Path
import subprocess

with Path("podcastark-handover/podcastark.sql").open("rb") as dump:
    subprocess.run(
        ["mysql", "--login-path=podcastark-restore", "--default-character-set=utf8mb4",
         "--binary-mode=1", "podcastark_restore"],
        stdin=dump,
        check=True,
    )
'@ | python -
```

这份 dump 已含表结构和 `alembic_version=0007_topic_domain`。恢复完这份备份无需重复执行相同迁移；后续代码新增迁移时另按项目流程升级。

## 从 MySQL 恢复完整搜索索引

仅用 `elasticdump --type=data` 导入当前 JSON 不会补回缺失向量。复用现有入口读取 SQL 中保存的向量，建立新物理索引、校验文档数后切换两个索引别名：

```powershell
$env:DATABASE_URL = 'mysql+pymysql://<user>:<password>@127.0.0.1:3307/podcastark_restore?charset=utf8mb4'
$env:ES_URL = 'http://127.0.0.1:9200'
.venv\Scripts\python.exe scripts/rebuild_es_from_active_release.py
```

连接目标应为本次专用恢复环境；重建会写 ES 和当前 release 的索引状态。该入口虽复用 `jobs/spark/index_builder.py`，实际运行的是纯 Python 重建函数，不需要启动 Spark，也不重新转写或生成文档向量。当前导出使用的 mapping 需要 IK，交接环境使用仓库 dev 配置中的 ES/IK 版本。

重建后分别验证单集/片段文档数量（366 / 373,037）、`text_vector` 的存在数量以及 `keyword`、`semantic`、`hybrid` 查询；只验证文档总数不够。API 的语义查询还须安装 embedding 依赖并加载 `BAAI/bge-m3`，不能以规则哈希模型替代。当前语料覆盖 10 个播客 / 4 个领域，可验证跨播客与跨领域检索。
