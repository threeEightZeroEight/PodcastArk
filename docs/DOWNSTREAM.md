# 成员 B 下游开发

本环境只运行 MySQL、Elasticsearch/IK、FastAPI 和 Vue，不启动采集、Whisper、Spark、Kafka 或旧 worker。上游增量事件联调另行连接 Kafka/indexer。现有交接数据来自一个播客，不能据此验收跨播客比较。

## 启动

前置：Docker Engine/Desktop 和 Compose v2。仓库根执行：

```powershell
if (!(Test-Path infra/downstream.env)) { Copy-Item infra/downstream.env.example infra/downstream.env }
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml config --quiet
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml up -d --build
```

默认访问 `http://localhost:5173`，API 为 `http://localhost:8000`。数据库使用独立 volume 和 `podcastark_downstream` 库，不复用旧开发栈；首次启动仍需导入交接数据。默认密码仅用于本机，修改 `MYSQL_PASSWORD` 时同步修改 `DATABASE_URL` 中的 URL 编码密码。

Docker Desktop 按用户安装后，如果当前终端还找不到 `docker`，重新打开终端，或将 `$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin` 加入当前进程 PATH；不需要重新安装 Docker。

首次构建 semantic 镜像安装 CPU torch；首次语义查询下载 BGE-M3，模型保存在命名 volume。已有片段向量仍需要同模型的查询编码器。需要断网运行时先完成模型缓存，再设置 `HF_HUB_OFFLINE=1`。只开发关键词搜索可将 `API_TARGET=runtime`、`EMBEDDING_PROVIDER=`，此时语义接口明确返回 501。

观点页默认只展示核验过的候选原文，并明确返回证据不足。要启用相对命题的立场分类，可自行在本地 `infra/downstream.env` 填写 `LLM_PROVIDER/LLM_MODEL/LLM_BASE_URL/LLM_API_KEY` 后重建 API 容器；未填写时不调用付费接口。密钥含 `$` 时用单引号保留字面值，配置文件不入 Git。

## 数据恢复

后续 A 交付少量新增节目时，使用 [单集数据包交接](./EPISODE_IMPORT.md) 的导出和追加导入命令；已有数据库无需清空或重新恢复全量备份。

交接目录 `podcastark-handover/` 和运行数据不入 Git/镜像。交接 SQL 含表结构和原始二进制向量，应按原始字节导入新库，不能通过 PowerShell `Get-Content` 文本管道。ES JSON 不含向量，恢复后必须从 MySQL 已有向量重建 ES；无需重转写或重算文档 embedding。安全恢复及检查见 `DOWNSTREAM_DATA.md`。

复用重建入口（运行前确认数据已导入）：

```powershell
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml exec api python scripts/rebuild_es_from_active_release.py
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml exec api python -m services.indexer.backfill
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

## 下游独立验收

不运行采集或 Kafka 也可以验证恢复后的数据和页面 API：

```powershell
.venv/Scripts/python.exe scripts/verify_downstream.py --api-url http://127.0.0.1:5173/api
```

脚本只读检查数据库健康、所有片段向量的覆盖率、三种搜索、元数据检索、长转写定位、推荐去重和原文引用。任何错误均以非零退出，不把 501/503 当成零命中实验。前端 `npm test` 验证交互；CI 同时运行 Python、索引消费者、实验脚本测试及前端测试/生产构建。

本轮实际恢复：**367 集（366 集全文已索引、1 集失败但元数据可查）、373,037 条片段及向量**，覆盖 10 个播客 / 4 个领域。浏览器已验证真实音频的 `?t=65` 跳转和同音频再次定位；管理表格为黑字、无底纹。

## 本机 Kafka 增量重放

已经有上游 Kafka 时，使用基础 Compose 的 `incremental` profile 并填写可达的 `KAFKA_BOOTSTRAP`。单机验收可以使用附加文件：

```powershell
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml -f infra/docker-compose.incremental.yml --profile incremental up -d --build kafka kafka-init indexer
docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml -f infra/docker-compose.incremental.yml --profile incremental exec -T indexer python scripts/verify_incremental.py
```

`kafka-init` 在启动消费者前幂等创建必需的两个 topic。重放工具显式发送 4 条测试事件，引用已有真实节目，验证元数据接入、重复全文事件和迟到发现事件；不创建原始节目、不触发转写、不修改上游表。它会更新 ES 派生文档并等待消费位点提交，不能作为只读检查使用。这个 Kafka 配置用于本地演示，删除 Kafka 容器会清空演示消息；业务 MySQL/ES 使用各自的持久化卷。

## 实验结果与限制

运行 `scripts/run_search_experiment.py --api-url http://127.0.0.1:8000` 生成真实结果。宿主机生成的 `data/experiments/*.json` 需要复制到 API 的 `/app/data/experiments/`，该目录有独立持久化卷，管理页面才会读取到结果。也可直接在 API 容器内运行实验。

当前标注只覆盖单集，其他单集的正确结果可能未标注，因此低分不能直接解释为全库检索质量差或相似度准确率。正式质量结论仍需扩大独立标注集。当前数据仅一个 podcast，跨播客实证需要 A 补充其他来源；趋势页目前按已发布主题及节目日期聚合，并未冒充尚未交付的 Spark 趋势产物。
