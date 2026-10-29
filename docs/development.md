# 开发与交接指南（Development & Handover）

> 本文件面向**新接手的开发者**：从零准备环境 → 配置依赖服务 → 初始化数据库 → 启动 API → 用受控真实数据验收。
> 项目**不自动加载 `.env`**（无 `python-dotenv`），所有配置以**进程环境变量**为准。

## 1. 环境要求

| 组件 | 版本 | 说明 |
|---|---|---|
| OS | Windows 10/11（本文以 Windows 为例；Linux/macOS 类同） | |
| Python | **3.12**（`uv` 托管） | `uv python install 3.12` |
| uv | ≥ 0.13 | `winget install --id astral-sh.uv -e` |
| Java | **17 或 21**（Temurin） | Spark 需要；ES 自带 JDK |
| MySQL | 8.0 | 端口 `3306` |
| Kafka | 3.9.x（KRaft 单节点） | 端口 `9092` |
| Elasticsearch | **9.5.1**（与 Python 客户端一致） | 端口 `9200`；中文搜索需 **IK 插件** |

依赖安装：
```bash
git clone <repo> && cd PodcastArk
uv sync --frozen            # 严格按 uv.lock 安装
```

## 2. 依赖服务（启动顺序与健康检查）

顺序：**MySQL → Kafka → Elasticsearch**。

| 服务 | 启动 | 健康检查 | 停止 |
|---|---|---|---|
| MySQL 8.0 | Windows 服务（`sc start MySQL` 或服务管理器） | `mysql -h 127.0.0.1 -P 3306 -u <user> -p -e "SELECT 1"` | 服务管理器 |
| Kafka 3.9（KRaft） | `<kafka>\bin\windows\kafka-server-start.bat <kafka>\config\kraft\<your>.properties` | `netstat -ano \| findstr :9092` | 关闭该窗口 / `kafka-server-stop.bat` |
| Elasticsearch 9.5.1 | `<es>\bin\elasticsearch.bat` | `curl http://127.0.0.1:9200/_cluster/health` → `green` | 结束该 `java` 进程 |

> Kafka 首次部署：`kafka-storage.bat random-uuid` → `kafka-storage.bat format -t <uuid> -c <props>`；
> 配置 `listeners/advertised.listeners` 指向 `localhost:9092`（详见仓库历史提交与 `infra/kafka`）。

## 3. 配置（`.env`，**禁止提交**）

复制 `.env.example` → `.env` 并填写；`.env` 已被 `.gitignore` 忽略。

| 变量 | 必填 | 说明 |
|---|---|---|
| `DATABASE_URL` | ✅ | `mysql+pymysql://<user>:<url-encoded-pwd>@localhost:3306/podcastark` |
| `KAFKA_BOOTSTRAP` | ✅（启用事件时） | `localhost:9092`；**未配置则 Worker 不注册 `PUBLISH_EVENT`（事件任务保持 PENDING）** |
| `ES_URL` | ✅（启用索引时） | `http://127.0.0.1:9200` |
| `INDEX_ENABLED` | 可选 | `true` 才注册 INDEX；缺 `ES_URL` 会 fail-fast（**不回退 Fake**） |
| `TRANSCRIBE_ENABLED` | 可选 | `true` 才注册 TRANSCRIBE（需 Whisper 模型） |
| `WHISPER_MODEL` / `WHISPER_CACHE_DIR` | 可选 | 默认 `small` / `data/models`（相对仓库根，**可配置成绝对路径或外接盘**） |
| `ANALYZE_ENABLED` | 可选 | `true` 才注册 ANALYZE（**规则式实现**，非语义模型） |
| `AUDIO_STORAGE_ROOT` | 可选 | 默认 `data/audio`（可配置到外接盘） |
| `PODCAST_INDEX_API_KEY` / `_SECRET` / `_BASE` | 可选 | Podcast Index 只读发现 |
| `COLLECTOR_FEEDS(_FILE)` | 采集时 | `podcast_id\|rss_url`（分号/换行分隔） |

**可配置路径**：`AUDIO_STORAGE_ROOT`、`WHISPER_CACHE_DIR`、`COLLECTOR_FEEDS_FILE` 均可用绝对路径（如外接 SSD）。

## 4. 数据库初始化

```bash
# 1) 建库（一次）
mysql -h 127.0.0.1 -u <user> -p -e "CREATE DATABASE podcastark CHARACTER SET utf8mb4;"
# 2) 迁移（须在 services/api 目录）
cd services/api && uv run alembic upgrade head      # → 0006_topic_releases
uv run alembic current
```

## 5. 统一 CLI（`services.cli`）

```bash
uv run python -m services.cli check          # 只读自检：配置/DB/迁移/Kafka/ES
uv run python -m services.cli health         # 健康检查（HEALTHY/UNHEALTHY）
uv run python -m services.cli collect        # 单次 RSS 采集
uv run python -m services.cli discover --q "python podcast" --max 5   # Podcast Index 只读预览
uv run python -m services.cli download-one --job-id <id>              # 只处理 1 个 DOWNLOAD（预检+原子领取+授权前置）
uv run python -m services.cli worker         # 持续处理（Ctrl+C 退出；会领取所有已注册类型任务）
uv run python -m services.cli run            # 采集调度 + Worker
```
> ⚠️ `worker`/`run` 会**领取队列中所有**已注册类型的任务——如只想验证单条，请用 `download-one`。

### API（真实 HTTP）
```bash
uv run uvicorn services.api.app.main:app --host 127.0.0.1 --port 8000   # 需 ES_URL（检索）
curl http://127.0.0.1:8000/health
curl "http://127.0.0.1:8000/episodes?podcast_id=<feed_id>&limit=5"
curl "http://127.0.0.1:8000/episodes/<episode_id>/segments"
curl "http://127.0.0.1:8000/search?q=python&mode=keyword&top_k=10&page=1"
```

### 检索能力边界（`/search`）

- **已实现**：`mode=keyword`（ES `segment_index` 别名，`multi_match` + IK 分词 / BM25），
  返回契约 `SearchResponse`/`SearchHit`（含 `highlight`、`jump_url`、`scores.bm25`、`topics`）。
  支持 `podcast_id`/`topic_ids`/`date_from`/`date_to` 过滤与分页。
  未显式传 `mode` 时按 `keyword` 执行，响应 `mode` 字段如实返回 `keyword`。
- **未实现（显式拒绝，不冒充）**：`mode=semantic|hybrid` 需要**真实 embedding provider** 生成
  查询向量；当前仅有规则式词袋向量（`RuleEmbeddingProvider`，非语义模型），故返回 **HTTP 501**。
- 依赖 `ES_URL`；未配置时返回 **503**。ES 不可用/查询失败返回 **503**。

## 6. 端到端验收（只读、可重复）

```bash
export KAFKA_BOOTSTRAP=localhost:9092        # 或写入 .env
uv run python scripts/verify_e2e.py
# 可选：验证真实 HTTP API（需先启动 uvicorn）
uv run python scripts/verify_e2e.py --api-url http://127.0.0.1:8000
```
输出示例（本机已验证）：
```
MySQL + 迁移    PASS  db=podcastark migration=0006_topic_releases
Kafka          PASS  connected（topics=4）
Elasticsearch  PASS  version=9.5.1 health=green docs={'episode_index': 1, 'segment_index': 17}
API + 已处理 episode PASS  health=ok segments=17 active_release=e2e-realpython-1 first_topic_ids=['7fc74b3f08846ac8'] search[q='Welcome']=1hits
RESULT=ALL_PASS
```

## 7. 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| `DATABASE_URL 未配置` | `.env` 不会自动加载 | 以**进程环境变量**注入，或让脚本/CLI 读取 `.env` |
| `迁移不匹配` | 未执行迁移 | `cd services/api && uv run alembic upgrade head` |
| Worker 启动即失败 | 缺 `KAFKA_BOOTSTRAP`（fail-fast） | 配置该变量；或仅用 `download-one`/测试 |
| `PublishEvent` 任务长期 PENDING | Kafka 未配置/未运行 | 启动 broker；Worker 未注册时不领取（不伪装成功） |
| ES 返回 `unknown analyzer [ik_max_word]` | IK 插件未安装 | 见 §8 |
| ES 集群 `yellow` | 单节点副本未分配 | `PUT /_settings {"index":{"number_of_replicas":0}}` |
| Spark 报 `HADOOP_HOME ... unset` | Windows 缺 winutils | 使用 SQLAlchemy 桥接数据管道，或部署 winutils / 在 Linux 运行 |
| 下载被拒 `目标解析到非公网地址` | 本机代理 fake-IP（如 198.18.0.0/15） | 设置 `DOWNLOAD_ALLOW_NON_PUBLIC_HOSTS=1`（仅开发环境） |
| `curl` 中文 JSON 报 `Invalid UTF-8` | 终端编码非 UTF-8 | 用 Python 客户端或 UTF-8 文件发送 |

## 8. Elasticsearch 9.5.1 + IK 插件（中文搜索）

- **兼容性**：ES 9.5.1 需 IK **9.x**（本项目已验证 `analysis-ik 9.5.1` 可加载）。
- **安装**（交互环境外需 `--batch` 自动确认安全策略例外）：
  ```bash
  <es>\bin\elasticsearch-plugin.bat install --batch https://get.infini.cloud/elasticsearch/analysis-ik/9.5.1
  # 重启 ES 生效
  ```
- **中文分词验证**（Python 客户端，避免终端编码问题）：
  ```python
  from elasticsearch import Elasticsearch
  es = Elasticsearch("http://127.0.0.1:9200")
  print(es.indices.analyze(analyzer="ik_max_word", text="播客知识检索")["tokens"])
  # 本机已验证：['播','客','知识','检索', ...]
  ```

## 9. 已知限制（如实说明）

1. **Analyzer 为规则式**（词袋哈希向量 + 规则 claims + 抽取式摘要）——**非语义模型**；`claims` 依赖线索词，可能为 0。
2. **Spark 数据管道**在 Windows 经 SQLAlchemy 桥接（无 winutils）；KMeans 仍为 MLlib 真实计算。
3. **API 为最小只读**（`/health`、`/episodes`、`/episodes/{id}/segments`、`/search`）；检索仅 `keyword`，
   推荐/观点/QA 等未实现。
4. **索引重建**当前为验证性子集（单 episode）；全量需遍历所有 episode。
5. **前端（`apps/web`）未包含在本仓库**。

## 10. 交接 Checklist

- [ ] `uv sync --frozen` 成功（Python 3.12）
- [ ] Java 17/21 就绪（Spark）
- [ ] MySQL 建库 + `alembic upgrade head` → `0006_topic_releases`
- [ ] Kafka 启动（9092）
- [ ] ES 9.5.1 启动（9200，green）+ IK 插件（中文分词）
- [ ] `.env` 填 `DATABASE_URL` / `KAFKA_BOOTSTRAP` / `ES_URL`（**不提交**）
- [ ] `uv run python scripts/verify_e2e.py` → `ALL_PASS`
- [ ] `uv run pytest services/worker/tests services/api/tests services/collector/tests -q` → 全绿