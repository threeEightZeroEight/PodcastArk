# 成员 B 下游开发

本环境只运行 MySQL、Elasticsearch/IK、FastAPI 和 Vue，不启动采集、Whisper、Spark、Kafka 或旧 worker。上游增量事件联调另行连接 Kafka/indexer。现有交接数据来自一个播客，不能据此验收跨播客比较。

## 启动

前置：Docker Engine/Desktop 和 Compose v2。仓库根执行：

```powershell
Copy-Item infra/downstream.env.example infra/downstream.env
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml config --quiet
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml up -d --build
```

默认访问 `http://localhost:5173`，API 为 `http://localhost:8000`。数据库使用独立 volume 和 `podcastark_downstream` 库，不复用旧开发栈；首次启动仍需导入交接数据。默认密码仅用于本机，修改 `MYSQL_PASSWORD` 时同步修改 `DATABASE_URL` 中的 URL 编码密码。

首次构建 semantic 镜像安装 CPU torch；首次语义查询下载 BGE-M3，模型保存在命名 volume。已有片段向量仍需要同模型的查询编码器。需要断网运行时先完成模型缓存，再设置 `HF_HUB_OFFLINE=1`。只开发关键词搜索可将 `API_TARGET=runtime`、`EMBEDDING_PROVIDER=`，此时语义接口明确返回 501。

## 数据恢复

交接目录 `podcastark-handover/` 和运行数据不入 Git/镜像。交接 SQL 含表结构和原始二进制向量，应按原始字节导入新库，不能通过 PowerShell `Get-Content` 文本管道。ES JSON 不含向量，恢复后必须从 MySQL 已有向量重建 ES；无需重转写或重算文档 embedding。安全恢复及检查见 `DOWNSTREAM_DATA.md`。

复用重建入口（运行前确认数据已导入）：

```powershell
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml exec api python scripts/rebuild_es_from_active_release.py
```

## 本机 API 开发

可以单独启动 Compose 中的 `mysql elasticsearch`，再使用 Python 3.12+ 和 Node 运行 API/Web：

```powershell
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements/downstream.txt
$env:DATABASE_URL='mysql+pymysql://podcastark:podcastark@127.0.0.1:3307/podcastark_downstream?charset=utf8mb4'
$env:ES_URL='http://127.0.0.1:9200'
.venv/Scripts/python.exe -m uvicorn services.api.app.main:app --port 8000
```

本机语义查询还需安装 CPU torch、`sentence-transformers==6.2.0` 和 `sentencepiece`，并设置 `EMBEDDING_PROVIDER=bge-m3`、`EMBEDDING_MODEL=BAAI/bge-m3`。前端在 `apps/web` 执行 `npm ci`、`npm run dev`，`/api` 自动代理到 8000。

依赖锁从仓库已有版本提取，更新命令：

```powershell
uv pip compile requirements/downstream.in --python-version 3.12 --universal -o requirements/downstream.txt
```

`down` 保留数据；不要使用 `down -v`，除非确实要删除本环境全部数据库和模型缓存。
