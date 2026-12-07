# PodcastArk · 播客方舟

**把长音频播客，变成可检索、可定位、可回听的知识片段。**

PodcastArk 是一个面向长音频内容发现的开源实践项目。它从公开播客 RSS 出发，完成音频下载、语音识别、片段建模、语义向量与索引构建，让用户的问题、转写原文和音频时间位置落在同一条时间线上。

[简体中文](README.md) · [English](README.en.md)

[![CI](https://github.com/threeEightZeroEight/PodcastArk/actions/workflows/ci.yml/badge.svg)](https://github.com/threeEightZeroEight/PodcastArk/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Node](https://img.shields.io/badge/node-20%2B-green)
![Elasticsearch](https://img.shields.io/badge/elasticsearch-8.13-yellow)
![License](https://img.shields.io/badge/license-MIT-green)

<p align="center">
  <img src="docs/generated/frontend-redesign/home-desktop.png" width="49%" alt="PodcastArk 首页" />
  <img src="docs/generated/frontend-redesign/search-desktop.png" width="49%" alt="PodcastArk 搜索页" />
</p>

---

## 为什么做这个项目

传统播客客户端通常按节目名、简介或关键词返回**一整期节目**。但用户真正想解决的问题往往是：

> “这个问题在哪一期、哪一分钟讲过？”

用户的问题表达与节目标题往往并不一致；即使找到相关单集，也要自己拖动进度条逐段试听。PodcastArk 把长音频切分成带时间戳的**片段**，在片段粒度上同时建立全文索引与语义向量索引，使检索结果可以直接返回原文、来源和可播放的时间位置。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 语义搜索 | 关键词 BM25、向量 kNN、混合 RRF 三种模式，返回高亮原文、时间区间与跳转链接 |
| 精准回听 | 命中片段可直接跳转到音频对应秒数，并同步高亮转写文本 |
| 智能推荐 | 以兴趣标签冷启动，结合近期搜索与收听位置，返回带理由的片段推荐 |
| 知识探索 | 全局主题图谱、主题趋势，以及跨播客的观点对比与原文溯源 |
| 观点证据 | 每条观点附带原文与时间戳；证据不足时明确返回 `insufficient_evidence` |
| 增量管线 | RSS 增量采集、GUID 去重、任务状态机、失败重试与事件驱动索引 |
| 可观测性 | 任务状态、处理耗时、失败原因与检索实验记录可查询 |

## 架构

项目采用**模块化单体 + 独立 Worker**，不拆微服务。整体分为三个平面：

```mermaid
flowchart LR
  RSS[RSS / Atom] --> Collector[Collector]
  Collector -->|入库| MySQL[(MySQL)]
  Collector -->|任务链| Worker[Worker]
  Worker -->|轻量事件| Kafka[(Kafka)]
  Kafka --> Indexer[Indexer]
  Indexer --> ES[(Elasticsearch)]
  MySQL -->|JDBC| Spark[Spark MLlib]
  Spark -->|主题结果| MySQL
  ES --> API[FastAPI]
  MySQL --> API
  API --> Web[Vue 3]
```

- **在线服务**：FastAPI 提供搜索、推荐、观点、回放与管理接口；Vue 3 负责页面与播放状态。
- **异步任务**：Collector 与 Worker 通过 MySQL `processing_jobs` 任务链协作，Kafka 只传递轻量事件（标识，不传全文与向量）。
- **离线计算**：Spark 对存量片段做全局主题聚类，结果发布回 MySQL，并由 Indexer 构建检索文档。

MySQL 保存业务事实与任务状态，Elasticsearch 负责召回，音频通过统一存储键交接——在线 API 不参与转写或聚类。

## 技术栈

| 层 | 技术 | 用途 |
| --- | --- | --- |
| 采集 | httpx、feedparser | RSS 抓取、解析与字段规范化 |
| 存储 | MySQL 8 + SQLAlchemy + Alembic | 业务事实、任务状态、向量与主题关系 |
| 消息 | Apache Kafka | 轻量事件与增量索引触发 |
| 检索 | Elasticsearch 8.13 + IK 分词 | BM25、kNN、混合召回 |
| 转写 | faster-whisper（CTranslate2、PyAV） | 本地语音识别，输出带时间戳片段 |
| 向量 | BAAI/bge-m3（1024 维） | 检索、推荐与聚类共用语义空间 |
| 离线计算 | PySpark + MLlib KMeans | 全局主题聚类与批量写出 |
| 在线 API | FastAPI + Uvicorn | REST API 与健康检查 |
| 前端 | Vue 3 + Vite + TypeScript + Pinia | 页面、图表与播放联动 |
| 可视化 | ECharts、Cytoscape、wavesurfer.js | 主题图谱、趋势与音频回放 |
| 编排 | Docker Compose | 本地中间件与 Spark 集群 |

## 快速开始

### 前置条件

- Python **3.12** 与 [uv](https://docs.astral.sh/uv/)
- Node.js **20+**（推荐 pnpm）
- Docker 与 Docker Compose
- （可选）Java 17/21，用于本地运行 Spark 作业
- Windows 用户建议在 **WSL2** 中运行 Docker 与命令行脚本

### 1. 克隆并安装依赖

```bash
git clone https://github.com/threeEightZeroEight/PodcastArk.git
cd PodcastArk
cp .env.example .env
uv sync --frozen
```

如需真实语义向量（BGE-M3），安装可选依赖：

```bash
uv sync --frozen --extra embedding
```

### 2. 启动基础设施

```bash
docker compose -f infra/docker-compose.yml up -d mysql elasticsearch zookeeper kafka
```

启动后：

- MySQL：`127.0.0.1:3306`
- Elasticsearch：`http://127.0.0.1:9200`
- Kafka：`127.0.0.1:9092`

> **中文检索需要 IK 分词器。** 基础版 Elasticsearch 镜像未内置 `analysis-ik`，请自行安装与 8.13.0 匹配的插件，或使用自建镜像。

### 3. 配置环境变量

项目**不会自动加载 `.env`**，配置以进程环境变量为准。可在当前 shell 中导出：

```bash
set -a
source .env
set +a
```

宿主机运行时，把连接地址改为本机端口（容器内则使用服务名）：

```bash
export DATABASE_URL="mysql+pymysql://podcastark:podcastark@127.0.0.1:3306/podcastark"
export ES_URL="http://127.0.0.1:9200"
export KAFKA_BOOTSTRAP="127.0.0.1:9092"
```

### 4. 初始化数据库

```bash
cd services/api
uv run alembic upgrade head
cd ../..
```

### 5. 自检并启动 API

```bash
uv run python -m services.cli check
uv run python -m services.cli health

uv run uvicorn services.api.app.main:app --reload --port 8000
```

打开 `http://127.0.0.1:8000/health` 应返回健康状态。

### 6. 启动前端

```bash
cd apps/web
npm install
npm run dev
```

默认访问 `http://127.0.0.1:5173`，`/api` 由 Vite 代理到 `http://127.0.0.1:8000`，可用 `VITE_API_TARGET` 覆盖。

### 7.（可选）启用真实转写与 Worker

默认不加载语音模型。需要处理真实音频时，在 `.env` 或当前 shell 中开启：

```bash
export TRANSCRIBE_ENABLED=true
export WHISPER_MODEL=small
export WHISPER_DEVICE=cpu
export WHISPER_COMPUTE_TYPE=int8

uv run python -m services.cli run
```

首次启用会联网下载模型，缓存目录由 `WHISPER_CACHE_DIR` 指定（默认 `data/models`，已被 `.gitignore` 忽略）。无 GPU 时推荐 `small` + CPU + `int8`。

### 已知问题：Kafka 的 advertised listener

Compose 中 Kafka 的 `KAFKA_ADVERTISED_LISTENERS` 是 `PLAINTEXT://kafka:9092`，宿主机默认无法解析 `kafka` 这个主机名。若在宿主机运行 Worker / API，请在 hosts 文件中加入：

```
127.0.0.1 kafka
```

Linux / macOS / WSL2 修改 `/etc/hosts`；Windows 修改 `C:\Windows\System32\drivers\etc\hosts`。也可以使用 Compose override 把 advertised listener 改为 `PLAINTEXT://127.0.0.1:9092`。

## 配置说明

完整变量见 [`.env.example`](.env.example)。常用项如下：

| 变量 | 说明 |
| --- | --- |
| `DATABASE_URL` | MySQL 连接串 |
| `ES_URL` | Elasticsearch 地址 |
| `KAFKA_BOOTSTRAP` | Kafka broker 地址；未配置时事件发布不会启用 |
| `EMBEDDING_PROVIDER` | 留空为规则式词袋向量（非语义）；设为 `bge-m3` 使用真实语义向量 |
| `EMBEDDING_DEVICE` | `auto` / `cuda` / `cpu` |
| `TRANSCRIBE_ENABLED` | 是否注册并初始化真实转写器，默认 `false` |
| `WHISPER_MODEL` | Whisper 模型规格，默认 `small` |
| `AUDIO_STORAGE_ROOT` | 音频存储根目录，默认 `data/audio` |
| `COLLECTOR_FEEDS_FILE` | 采集来源文件，每行 `podcast_id\|rss_url` |
| `INDEX_ENABLED` | 是否注册索引处理器；启用时必须配置 `ES_URL` |
| `ANALYZE_ENABLED` | 是否注册分析处理器 |

> `.env`、`docs/podcastAPI`、`data/` 均已被 `.gitignore` 忽略。请勿提交真实密钥、音频、模型或数据导出。

## 数据与模型

当前演示数据集为：

- **10 档播客 / 367 集**（366 集完成索引）
- **373,037 个片段**
- **44 个全局主题**（technology、health、film、literature 四个领域）
- 片段向量 **1024 维**（float32）

数据来源于公开播客的 RSS / Atom feed。系统只处理明确允许处理的来源，缺少 `audio_url` 的条目会被跳过。

模型：

- **BAAI/bge-m3**（1024 维，多语言语义向量）
- **faster-whisper**（本地语音识别）

音频、模型缓存、数据库导出与索引导出均位于 `data/`，**不随仓库分发**。要复现完整链路，需要自行准备合法可处理的 RSS 源与音频。

## API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/health` | 健康检查 |
| `GET` | `/search` | 片段搜索，支持 `keyword` / `semantic` / `hybrid` |
| `GET` | `/search/episodes` | 单集级搜索 |
| `GET` | `/episodes/{id}` | 单集元数据 |
| `GET` | `/episodes/{id}/transcript` | 转写内容与片段 |
| `GET` | `/episodes/{id}/segments` | 片段列表 |
| `GET` | `/recommendations/home` | 首页推荐（带理由） |
| `GET` | `/topics` | 主题列表 |
| `GET` | `/topics/{id}/graph` | 主题关系图 |
| `GET` | `/topics/{id}/trend` | 主题趋势 |
| `GET` | `/topics/{id}/opinions` | 跨播客观点对比 |
| `POST` | `/qa/ask` | 基于检索证据的问答 |
| `GET` | `/admin/jobs` | 任务状态 |
| `GET` | `/admin/stats` | 数据与处理统计 |
| `POST` | `/admin/jobs/{id}/retry` | 重试失败任务 |
| `POST` | `/feeds` | 纳入新的 RSS 来源 |

完整契约见 [`packages/contracts/openapi.yaml`](packages/contracts/openapi.yaml)。未配置真实语义向量时，`semantic` 与 `hybrid` 会明确返回 `501`，不会用规则向量冒充语义结果。

## 项目结构

```text
services/api/        FastAPI、ORM、Alembic 迁移
services/collector/  RSS 采集、规范化、去重与调度
services/worker/     Runner、下载、转写、分析、事件与索引处理器
services/indexer/    Kafka 消费与增量索引
jobs/spark/          主题聚类、索引重建与主题发布
apps/web/            Vue 3 前端
packages/contracts/  OpenAPI、事件契约与共享类型
infra/               Docker Compose 与中间件配置
scripts/             验收、评测与运维脚本
docs/                设计文档、开发指南与实验记录
data/                运行时数据（音频、模型缓存）——不提交
```

## 当前状态与限制

这是一个可运行、可验证的端到端实践项目，但不是生产级平台。公开前需要明确的边界：

- 仓库**不包含**演示数据、音频与模型；克隆后需要自备 RSS 源并完成处理。
- 语义检索依赖 `EMBEDDING_PROVIDER=bge-m3` 与真实向量；规则式词袋向量不能与 BGE-M3 混比。
- 转写默认关闭，首次启用需要下载模型；CPU 转写长音频耗时较长。
- 中文关键词检索需要额外安装 IK 分词插件。
- 任务队列基于 MySQL 单库轮询，适合中小规模；更高吞吐场景需要分片或专业队列。
- 管理接口未提供生产级鉴权与多租户隔离，默认凭据只适用于本地开发。
- 部分页面与知识探索功能依赖真实处理数据；空库启动时只能看到空状态。
- 离线文本清洗与索引重建仍在演进，相关脚本不代表已具备完整生产能力。

## 开发与测试

```bash
# 离线测试（不联网、不下载模型、不连接 MySQL/Kafka）
uv sync --frozen
uv run pytest services scripts/tests -q

# 前端类型检查与构建
cd apps/web
npm ci
npm run build
```

CI 配置见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)，在 push 与 PR 时执行后端离线测试、Alembic 离线 DDL 检查与前端构建。

更多环境准备、依赖服务、数据库初始化、CLI 与故障排查，见 [`docs/development.md`](docs/development.md)；数据模型、状态机与实现细节见 [`docs/PodcastArk 具体实现文档.md`](docs/PodcastArk%20具体实现文档.md)。

## 贡献

欢迎提交 Issue 与 Pull Request：

1. 先开 Issue 描述问题或改进点，较大改动请先讨论方案。
2. Fork 仓库，基于 `main` 创建分支。
3. 提交信息遵循 [Conventional Commits](https://www.conventionalcommits.org/)（如 `fix(worker): ...`、`feat(search): ...`）。
4. 提交前运行后端测试与前端构建；不要提交密钥、音频、模型或数据导出。
5. PR 描述中说明改动动机、影响范围与验证方式。

## 许可证

本项目采用 [MIT License](LICENSE)。

Copyright (c) 2026 PodcastArk contributors.

## 致谢

PodcastArk 建立在以下开源项目与模型之上：

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 与 CTranslate2
- [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3)
- [Apache Spark](https://spark.apache.org/)、[Apache Kafka](https://kafka.apache.org/)
- [Elasticsearch](https://www.elastic.co/elasticsearch/)
- [FastAPI](https://fastapi.tiangolo.com/)、[Vue 3](https://vuejs.org/)、[Vite](https://vitejs.dev/)
- [wavesurfer.js](https://wavesurfer.xyz/)、[ECharts](https://echarts.apache.org/)、[Cytoscape.js](https://js.cytoscape.org/)

感谢所有公开播客创作者提供的内容与 RSS 接口。