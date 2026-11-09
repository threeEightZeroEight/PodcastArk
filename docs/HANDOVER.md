# PodcastArk 交接文档（前端接手专用）

> 面向**接手前端开发**的同学。本项目的后端数据管线（采集 / 下载 / 转写 / 分析 / 索引）**已全部跑完**，
> 你**不需要**部署采集与转写管线，**不需要**重新下载或转写播客。
> 你只需要：**导入数据 → 运行只读 API → 改写前端**。

---

## 1. 交接目标与边界

| 你要做的 | 你不必做的 |
| --- | --- |
| 拿到 **MySQL 数据** + **ES 索引数据** | 重新抓取 RSS / 下载音频 |
| 运行**只读 API**（FastAPI，20 个端点） | 部署 worker / collector 管线 |
| 改写 `apps/web` 前端 | 重新转写（Whisper）/ 重新生成向量（BGE-M3） |
| （可选）微调 API 展示 | 处理新播客 |

**一句话**：后端已完成并把数据落库；你专注于前端呈现与交互。

---

## 2. 已经完成的内容（现状）

- **数据规模**：Real Python Podcast 全 feed（318 集）+ 第二批健康/影视/文学 9 档播客（49 集）
  已处理入库并写入 Elasticsearch。当前实测：**366 / 367 集 `INDEXED`**（仅 Real Python 1 集 `FAILED`）、
  **373,037 个段落**；活跃聚类发布 `active_release = auto-20261108`（**44 个主题**：
  technology 20 / health 8 / film 8 / literature 8，**373,037 条 `segment_topics`**），
  `index_status = READY`。播客按 `podcasts.category` 分为 technology / health / film / literature 四个领域。
- **后端服务**：`services/api`（FastAPI）提供 20 个 REST 端点，**只读**为主
  （写端点：`admin/jobs/{id}/retry` 重试单个任务、`POST /feeds` 纳入新 feed）。
- **前端**：`apps/web`（Vue3 + Vite + TypeScript + Pinia + ECharts + Cytoscape + wavesurfer.js），
  7 个页面已实现（播放清单路由重定向到首页），可作为改写起点。
- **契约**：`packages/contracts/openapi.yaml`（**唯一权威**），前端类型见 `apps/web/src/api/types.ts`。

---

## 3. 交付物清单

| 交付物 | 说明 | 是否必需 |
| --- | --- | --- |
| `data/export/podcastark.sql` | MySQL 业务数据全量导出（**1.8 GB / 1,932,484,726 bytes**，11 张表，已生成） | ✅ 必需 |
| `data/export/episode_index.json` | 单集索引数据（**299 KB / 306,086 bytes**，**366** 文档，已生成） | ✅ 若要用搜索/语义检索 |
| `data/export/segment_index.json` | 段落索引数据（**255 MB / 266,964,675 bytes**，**373,037** 文档，已生成） | ✅ 若要用搜索/语义检索 |
| `data/export/episode_index_v1.mapping.json` | `episode_index_v1` 的 ES mapping（建索引时必用） | ✅ 若要用搜索/语义检索 |
| `data/export/segment_index_v1.mapping.json` | `segment_index_v1` 的 ES mapping（建索引时必用） | ✅ 若要用搜索/语义检索 |
| `data/export/SHA256SUMS.txt` | 上述文件的 SHA256 校验清单 | ✅ 传输后先校验 |
| `data/export/podcastark-handover-20261109.tar.gz` | 打包后的完整交接包（**1.5 GB**，内含上述文件与目录 `podcastark-handover/`） | ✅ 推荐直接交付 |
| `data/export/podcastark-handover-20261109.tar.gz.sha256` | 压缩包 SHA256 校验 | ✅ 传输后先校验 |
| 本仓库代码 | 含 `apps/web` + `services/api` + 契约 | ✅ 必需（跑 API + 改前端） |
| `data/models/`（Whisper / BGE-M3） | 仅当你要重新处理时才需要 | ❌ 不需要 |
| `data/audio/`（音频文件） | 仅当你要重新转写时才需要 | ❌ 不需要（前端播放走在线 `audio_url`） |

> `data/` 已被 `.gitignore` 忽略，导出文件通过**网盘 / 移动硬盘**等渠道交付，**不随 git 仓库传输**。
> `docs/img/` 下 4 张原型图同样**不提交 git**。
>
> 传输后先校验：`cd data/export && sha256sum -c SHA256SUMS.txt`。
> 若交付压缩包：先 `sha256sum -c podcastark-handover-20261109.tar.gz.sha256`，解压后
> `cd podcastark-handover && sha256sum -c SHA256SUMS.txt`。

---

## 4. 最小运行环境（不含采集/转写）

```
[ MySQL ]  ← 导入 podcastark.sql
    ▲
    │
[ ES ]     ← 导入索引数据（搜索/语义用）
    ▲
    │
[ API ]    ← 只跑 services/api（uvicorn），连上面两个
    ▲
    │  /api（同源代理）
    │
[ 前端 apps/web ]  ← 你主要改这里
```

**依赖**：Python 3.12 + `uv`（跑 API）；Node 20+（跑前端）；Docker（推荐，起 MySQL/ES）。

> 若你本地已有 MySQL / Elasticsearch，也可直接用，只要改 `.env` 的连接串。

---

## 5. 数据导出 / 导入

> **本次交接的数据已经导出完成**，位于 `data/export/`。下面保留导出方法，便于日后重新导出。

### 5.1 MySQL 业务数据

**导出（已执行，产物 `data/export/podcastark.sql`，约 1.8 GB）：**

```bash
# 容器方式（本项目开发环境；--no-tablespaces 避免 PROCESS 权限错误）
docker exec podcastark-dev-mysql \
  mysqldump -upodcastark -ppodcastark --single-transaction --no-tablespaces \
  --default-character-set=utf8mb4 podcastark > podcastark.sql

# 或本地 MySQL
mysqldump -h 127.0.0.1 -P 3307 -upodcastark -ppodcastark \
  --single-transaction --no-tablespaces --default-character-set=utf8mb4 podcastark > podcastark.sql
```

**导入（交接人机器）：**

```bash
mysql -h 127.0.0.1 -P 3306 -u<user> -p <db> < podcastark.sql
# 或：docker exec -i <mysql容器> mysql -u<user> -p<pass> <db> < podcastark.sql
```

> 表结构由 Alembic 迁移管理（当前 head = `0007_topic_domain`）。`podcastark.sql` 已含全部表与数据，
> 导入后**无需**再跑 `alembic upgrade`。

### 5.2 Elasticsearch 索引（搜索/语义检索必需）

ES 不随 MySQL dump 交付。**本次实际使用 elasticdump 导出 `--type=data`**：

```bash
# 导出（已执行，产物在 data/export/）
npx elasticdump --input=http://localhost:9200/segment_index --output=./segment_index.json --type=data
npx elasticdump --input=http://localhost:9200/episode_index --output=./episode_index.json --type=data

# 导入（交接人机器）：**必须先按 mapping 建索引**，再灌数据
npx elasticdump --input=./segment_index.json --output=http://localhost:9200/segment_index_v1 --type=data
npx elasticdump --input=./episode_index.json --output=http://localhost:9200/episode_index_v1 --type=data
```

> ⚠️ **别名约定**：线上查询固定走别名 `episode_index` / `segment_index`，它们当前指向实体索引
> `episode_index_v1` / `segment_index_v1`。导入时请先按 `data/export/*_v1.mapping.json` 建 `_v1` 实体索引，
> 再灌数据并建别名，**不要**直接建同名别名。
> 本次导出实测：`episode_index` = **366** 文档，`segment_index` = **373,037** 文档。
> 建别名：`curl -X POST "http://localhost:9200/_aliases" -H 'Content-Type: application/json' -d '{"actions":[{"add":{"index":"episode_index_v1","alias":"episode_index"}},{"add":{"index":"segment_index_v1","alias":"segment_index"}}]}'`
>
> 索引 mapping（中文 IK 分词、`text_vector` dense_vector 等）见 `services/worker/search_index.py` 的
> `SEGMENT_INDEX_MAPPINGS` / `EPISODE_INDEX_MAPPINGS`。

### 5.3 若你只想做"最小前端"（不接搜索）

前端若暂不改"搜索/语义"，可**只导入 MySQL** 并运行 API 的以下端点即可：
`/episodes`、`/episodes/{id}`、`/episodes/{id}/transcript`。
（这些不依赖 ES；`/recommendations/home` 在无 interests/历史信号时回退 MySQL，有信号时需要 ES + embedding。）

### 5.4 第二批增量导入（上游重新补数据时）

第二批 9 档播客只处理人工选定的 49 集，**不要用 `POST /feeds`**（9 个 feed 共 1002 集，会全量建下载任务）：

```bash
python scripts/import_selected_episodes.py --manifest scripts/manifests/batch2_domains.json
# 只检查标题匹配：加 --dry-run
```

脚本只把清单标题匹配的集写入 `episodes` 并建 DOWNLOAD 任务，同时写入 `podcasts.category`。
失败重试用 `scripts/retry_failed_episodes.py --all-batch2`；长集被误回收时用 `scripts/recover_running_job.py`。
聚类与 ES 收尾可参考 `scripts/wait_and_cluster_batch2.sh`。

---

## 6. API 契约（前端要对接的接口）

**Base**：本仓库 API 路由**无 `/api/v1` 前缀**（契约 `servers.url` 写的 `/api/v1` 未在实现中使用）。
前端统一以 `/api` 前缀调用，由 Vite/nginx 代理去掉 `/api` 转发到 API（见 §7.2）。

| 端点 | 方法 | 用途 | 依赖 |
| --- | --- | --- | --- |
| `/health` | GET | 健康检查 + 迁移版本 | MySQL |
| `/episodes` | GET | 单集列表（`podcast_id`/`status`/`limit`/`offset`，返回 `total`） | MySQL |
| `/episodes/{id}` | GET | 单集元数据 | MySQL |
| `/episodes/{id}/transcript` | GET | 转写段落 | MySQL |
| `/episodes/{id}/segments` | GET | 段落 + 当前 release 的 `topic_ids` | MySQL |
| `/podcasts` | GET | 播客目录（`category` 过滤 + `episode_count`） | MySQL |
| `/topics` | GET | 当前发布 release 的主题目录（`category` 过滤 + `segment_count`） | MySQL |
| `/search/episodes` | GET | 单集元数据检索（标题/摘要） | MySQL |
| `/search` | GET | 三模式检索（`keyword`/`semantic`/`hybrid`，`group_by=episode`） | ES（+embedding 供 semantic/hybrid） |
| `/recommendations/home` | GET | 首页推荐（`interests` + `recent_searches` + `recent_episode_ids`；无信号回退最新） | ES + embedding（无信号时 MySQL） |
| `/topics/{id}/graph` | GET | 主题图谱（`depth`） | MySQL |
| `/topics/{id}/trend` | GET | 主题趋势（`range`=week/month/year） | MySQL |
| `/topics/{id}/opinions` | GET | 观点对比（按 stance 分组） | MySQL（LLM 供 summary） |
| `/qa/ask` | POST | 有来源问答（`question`,`top_k`） | ES + embedding（+LLM） |
| `/admin/stats` | GET | 数据中心统计 | MySQL + ES |
| `/admin/jobs` | GET | 任务列表（`status`,`page`） | MySQL |
| `/admin/jobs/{id}/retry` | POST | 重试单个失败任务（**写端点**） | MySQL |
| `/admin/experiments/search` | GET | 检索实验结果（只读） | 文件 |
| `/discover` | GET | Podcast Index **只读发现**（`q`,`max_results`），不写库 | Podcast Index API |
| `/feeds` | POST | 把 RSS 纳入采集并立即抓取（**写端点**，body `{rss_url,podcast_id?,title?,feed_id?,authorized?}`） | MySQL + RSS |

**完整字段定义**见 `packages/contracts/openapi.yaml`；**TypeScript 类型**见 `apps/web/src/api/types.ts`（可直接复用）。

**关键约定**：
- `jump_url` 统一格式 `/episode/{episode_id}?t={floor(start_ms/1000)}` —— 跳转/播放均用它。
- 检索能力边界：`semantic`/`hybrid` 需真实 embedding provider，未配置返回 **501**（前端应优雅降级到 keyword）。
- 观点/问答证据不足时 `insufficient_evidence=true`（前端应差异化文案）。

---

## 7. 前端工程（`apps/web`）

### 7.1 结构

```
apps/web/
  src/
    api/client.ts        # 所有后端调用（axios，baseURL=/api）
    api/types.ts         # 契约 TS 类型
    router/index.ts      # 7 个页面 + 重定向（playlist 重定向到首页）
    stores/player.ts     # 全局播放器状态（Pinia）
    components/          # 页面组件（PlayerBar/SegmentCard/KnowledgeGraph/TrendChart/...）
    views/               # 7 页面（Home/Search/Episodes/Discovery/Episode/Explore/Admin）
  vite.config.ts         # /api 代理 + 端口
  Dockerfile / nginx.conf# 生产镜像（nginx 反代 /api → api:8000）
```

### 7.2 启动与对接后端

```bash
cd apps/web
npm install --registry=https://registry.npmmirror.com
npm run dev            # http://localhost:5173，/api 代理到后端 :8000
# 后端地址不同时： VITE_API_TARGET=http://your-api:8000 npm run dev
```

- 页面路由：`/home`、`/search`、`/episodes`（全部集）、`/discover`（发现）、`/episode/:id`、
  `/explore`（知识探索）、`/admin/dashboard`（数据中心）。
- 改写建议：保持 `api/client.ts` 与 `types.ts` 对齐契约；页面只管展示与交互，不直接改后端。

---

## 8. 数据模型（MySQL 主要表）

| 表 | 说明 |
| --- | --- |
| `podcasts` | 播客（feed）元数据；`category` 领域（technology/health/film/literature）、`allowed_for_processing` 授权门禁、`license_status` |
| `episodes` | 单集（`status`：QUEUED→DOWNLOADING→TRANSCRIBED→ANALYZING→INDEXED/FAILED；`published_at`、`duration_sec`、`audio_url`、`metadata_indexed_at`/`full_indexed_at`） |
| `segments` | 段落（`episode_id`、`start_ms`/`end_ms`、`text`） |
| `topics` / `segment_topics` | 主题与"段落-主题"关联（**按 release 版本**，`topic_active_release` 指示当前有效 release；`topics.domain` 为领域标签） |
| `claims` | 规则式抽取的观点/主张（stance、confidence、证据） |
| `vector_embeddings` | 向量（`kind`=SEGMENT/TOPIC，1024 维 BGE-M3） |
| `processing_jobs` | 任务链（DOWNLOAD/TRANSCRIBE/ANALYZE/INDEX/PUBLISH_EVENT） |
| `topic_releases` / `topic_active_release` | 聚类发布版本与激活指针 |
| `alembic_version` | 迁移版本（当前 `0007_topic_domain`） |

> 注意：`claims.topic_id` 当前为空；观点按主题的正确关联是 `topic → segment_topics(当前 release) → segments → claims`。

---

## 9. 环境变量（跑 API 时）

复制 `.env.example` 为 `.env`，**至少**填：

```
DATABASE_URL=mysql+pymysql://<user>:<pass>@<host>:<port>/<db>
ES_URL=http://<es-host>:9200
```

可选（启用语义/问答）：

```
EMBEDDING_PROVIDER=bge-m3           # semantic/hybrid 必需
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_DIM=1024
EMBEDDING_DEVICE=cpu                # 或 cuda
EMBEDDING_CACHE_DIR=data/models/embeddings
HF_HUB_OFFLINE=1                    # 模型已缓存时，避免联网阻塞

LLM_PROVIDER=deepseek              # qa/ask 与 opinions summary 真实生成（可选）
LLM_MODEL=deepseek-chat
LLM_API_KEY=<your-key>
```

> 未配置 embedding → `/search?mode=semantic|hybrid` 返回 **501**；未配置 LLM → `/qa/ask` 按规格**降级**（返回真实引用 + `insufficient_evidence=true`），不伪造答案。

---

## 10. 只跑 API（不跑采集/转写）

**方式 A：本机 venv**

```bash
uv sync --frozen
cd services/api && uv run alembic upgrade head   # 若未导入含表结构的 dump 才需要
uv run uvicorn services.api.app.main:app --host 0.0.0.0 --port 8000
```

> 若用 `podcastark.sql`（已含表结构），**跳过** `alembic upgrade`。

**方式 B：本仓库 dev compose（推荐，起 MySQL/ES/api/web）**

```bash
# 在 WSL Ubuntu 中、仓库根目录执行
bash scripts/start_dev.sh up -d
```

> ⚠️ **不要用 `docker compose --env-file .env`**：Compose 会对 `.env` 中的值做变量插值，
> `PODCAST_INDEX_API_SECRET` 里的 `$` 会被吞掉（长度 40→31），导致发现接口 401。
> 必须用 `scripts/start_dev.sh`（它把含 `$` 的密钥 export 到宿主环境再交给 Compose）。

> ⚠️ 用 `docker cp` 临时塞进容器的代码，在 `docker compose up --force-recreate` 后会丢失；
> 重建 api/worker 时需重新构建镜像或重新 `cp`。

---

## 11. 常见问题

- **前端搜索 503/501？** 搜索依赖 ES（503=ES 不可达）与 embedding（501=未配置 provider）；先确认 ES 与 `.env`。
- **音频不能播？** 前端播放用 `episode.audio_url`（在线 CDN），不需本地音频文件。
- **中文字段乱码？** MySQL 连接需 `charset=utf8mb4`（`DATABASE_URL` 已含 `pymysql`，确保 DB/表 utf8mb4）。
- **主题标签为空？** `topic_ids` 来自 Spark 聚类发布；若某些集未跑聚类，`topic_ids` 可能为空，属正常。

---

## 12. 已知限制（交接前必读）

| 限制 | 说明 / 处理 |
| --- | --- |
| **前端无用户体系** | 没有 `users` 表/JWT 鉴权，收藏、关注和社区均未实现。推荐使用的"最近搜索/收听"是 **localStorage 匿名历史**，不跨设备、不跨浏览器，也不写入服务端用户画像。 |
| **主题名为 LLM 生成** | 44 个主题标签由 DeepSeek 基于 c-TF-IDF 候选词生成，不是 KMeans 原始词频；重新聚类后需重跑 LLM 命名（`scripts/rename_topics_llm.py`）。 |
| **容器内语义检索依赖宿主 venv** | 镜像未装 torch/sentence-transformers（在线构建超时），api/worker 通过挂载宿主的 `site-packages` 到 `/opt/hostsite` 并提供 `PYTHONPATH` 才能加载 BGE-M3；还需 `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1`。换机器时要同步准备 venv 或改镜像。 |
| **Analyzer 为规则式** | 词袋哈希向量 + 规则 claims + 抽取式摘要；未配置 `EMBEDDING_PROVIDER=bge-m3` 时语义检索返回 501。 |
| **索引为全量** | 已从 `active_release=auto-20261108` 全量重建，`index_status=READY`；`episode_index` 366 文档、`segment_index` 373,037 文档。Real Python 仍有 1 集 `FAILED`，故总集数 367 中 366 已索引。 |
| **ES 版本强绑定** | 线上索引基于 **ES 9.5.1 + IK 9.5.1**；交接环境需保持一致，否则 IK 分词或 `dense_vector` 报错。 |
| **`docs/img/` 不入库** | 4 张原型图仅作参考，未加入 git。 |
| **根目录 `.env` 不自动加载** | 项目无 `python-dotenv`，本机跑 CLI/API 需显式注入环境变量；`verify_e2e.py` 会自行读取 `.env` 作为缺省值。 |

---

## 13. 联系与仓库

- 仓库：`origin`（GitHub）— 见 `git remote -v`。
- 契约（权威）：`packages/contracts/openapi.yaml`
- 实现文档：`docs/PodcastArk 具体实现文档.md`（分阶段计划、状态机、数据模型）
- 开发文档：`docs/development.md`
- 部署文档：`docs/DEPLOYMENT.md`
