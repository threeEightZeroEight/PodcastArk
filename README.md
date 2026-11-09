# PodcastArk · 播客方舟

基于大数据与多模态智能分析的播客内容发现与语义检索平台。从"发现一档播客"升级到"发现播客中的知识"。

> **新接手开发者请先读 [`docs/development.md`](docs/development.md)**（环境准备、依赖服务、数据库初始化、CLI、端到端验收、故障排查）。
> **成员 B 完整下游开发**请读 [`docs/DOWNSTREAM.md`](docs/DOWNSTREAM.md)：独立 Docker 环境、真实数据恢复、三模式检索和 Kafka 重放验收。
> **A/B 单集增量交接**请读 [`docs/EPISODE_IMPORT.md`](docs/EPISODE_IMPORT.md)：导出带向量的单集 JSON，追加到已有数据库并同步 ES。
> **只改前端**请直接看 [`docs/HANDOVER.md`](docs/HANDOVER.md)（交接清单 + 数据导入）与 [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)（部署路径）。

## 定位

- **核心问题**：内容发现难、信息定位难、知识获取慢、知识关联弱、内容持续增长。
- **当前数据**：10 档播客 / 367 集（366 INDEXED）/ 373,037 段，覆盖技术、健康、影视、文学四领域；活跃主题发布 `auto-20261108`（44 个主题）。
- **两大创新主线**：时间感知语义检索、跨播客观点碰撞与原文溯源。

## 架构

模块化单体 + 独立 Worker（不拆微服务）：

- `services/api`：FastAPI 单体（在线服务；**完整 REST API**，对齐 `openapi.yaml` 全部端点：搜索/单集元数据·转写/主题图谱·趋势·观点/推荐/问答/管理看板）。
- `services/collector` / `services/worker`：采集与数据管线的 Worker（下载 / 转录 / 分析 / 发布事件 / 索引），经 MySQL `processing_jobs` 任务链 + Kafka 事件协作。
- `jobs/spark`：离线批处理（主题聚类 / 全量索引重建）。

## 技术栈

- 后端：FastAPI + SQLAlchemy + MySQL + Kafka + Elasticsearch（客户端 `elasticsearch 9.5.1`）
- 转写：**faster-whisper**（本地推理；Windows 下经 PyAV 解码，`av<19`）
- 检索：ES `keyword / semantic / hybrid`（`/search` 已实现；hybrid 为 BM25 + BGE-M3 的 RRF 融合）
- Embedding：**BGE-M3**（`BAAI/bge-m3`，1024 维，真实语义向量，本地推理）；无 GPU 自动回退 CPU；未启用时为规则式哈希词袋向量（非语义）
- 前端：**`apps/web`（Vue3 + Vite + TypeScript + Pinia）**，ECharts / Cytoscape / wavesurfer.js；7 页面（首页/搜索/全部单集/发现播客/单集详情/知识探索/数据中心），经 Vite 代理调用后端 `/api`。

## 决策基线（Phase 0 锁定）

| 决策 | 默认值 |
| --- | --- |
| 语言 | 中文（ES 用 **IK 分词**） |
| Embedding | `BAAI/bge-m3`（1024 维，真实语义向量）已接入；无 GPU 自动回退 CPU |
| LLM | OpenAI 兼容接口（**DeepSeek 已接入**：QA 答案 + 观点 summary 真实生成；无 key/失败按规格降级） |
| Whisper/GPU | 无 GPU 用 `small`/`base`（本机 `small` 已验证） |
| 规模 | 当前 **10 档播客 / 367 集（366 INDEXED）/ 373,037 段**，覆盖技术/健康/影视/文学四领域 |

## 目录结构

```
services/api/        FastAPI + ORM + Alembic 迁移（services/api/alembic）
services/collector/  RSS 采集、Podcast Index 只读发现
apps/web/            Vue3 前端（Vite + TS + Pinia + ECharts + Cytoscape + wavesurfer.js）
services/worker/     Worker（Runner/下载/转录/分析/事件/索引）；services/cli.py 为统一入口
jobs/spark/          离线批处理（topic_clustering / index_builder / topic_publication）
scripts/             运维与验收脚本（verify_e2e.py / start_dev.sh / export_handover_data.sh）
packages/contracts/  契约层（openapi.yaml / events/*.json / models.py / types.ts）
infra/               docker-compose + mysql/es/kafka 参考配置
docs/                设计文档、development.md（开发交接）、HANDOVER.md（前端交接）、DEPLOYMENT.md（部署）
data/                运行时数据（音频、Whisper 模型缓存）——**已 gitignore**
```

## 快速开始（Windows 本地）

```powershell
# 0) 前置：Python 3.12 + uv、Java 17/21、MySQL 8、Kafka 3.9、Elasticsearch 9.5.1(+IK)
git clone <repo> ; cd PodcastArk
uv sync --frozen

# 1) 配置（不提交）：复制并填写 .env
Copy-Item .env.example .env      # 填 DATABASE_URL / KAFKA_BOOTSTRAP / ES_URL

# 2) 建库 + 迁移
mysql -h 127.0.0.1 -u <user> -p -e "CREATE DATABASE podcastark CHARACTER SET utf8mb4;"
cd services/api ; uv run alembic upgrade head ; cd ../..

# 3) 启动依赖服务：MySQL → Kafka → Elasticsearch（端口 3306 / 9092 / 9200）

# 4) 自检
uv run python -m services.cli check
uv run python -m services.cli health

# 5) 端到端验收（只读、可重复）
uv run python scripts/verify_e2e.py            # 期望 RESULT=ALL_PASS
```

完整环境/服务/配置/故障排查见 **[`docs/development.md`](docs/development.md)**；实现计划、状态机、数据模型见 [`docs/PodcastArk 具体实现文档.md`](docs/PodcastArk%20具体实现文档.md)。

## 前端（`apps/web`）

> 只改前端且数据已由上一手导出时：先按 [`docs/HANDOVER.md`](docs/HANDOVER.md) §5 导入
> `data/export/podcastark.sql` 与 ES 索引，再启动只读 api。完整部署见 [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)。

```bash
cd apps/web
npm install --registry=https://registry.npmmirror.com   # 或默认源
npm run dev        # http://localhost:5173 ；/api 代理到后端 :8000（VITE_API_TARGET 可覆盖）
npm run build      # 类型检查 + 产出 dist/
```

## 约束（实现自查）

- 推荐结果必须带 `reason`；观点必须带原文证据 + 来源时间戳，证据不足返回 `insufficient_evidence=true`。
- 真实数据只来自转写，LLM 仅抽取/组织，不编造；Mock 用 `X-Mock` 头标识。
- 事件 payload 轻量化（向量/全文不入 Kafka）。
- **授权门禁**：未授权 Feed（`allowed_for_processing=0`）的任务不得下载/处理；单条验证请用 `download-one`。
