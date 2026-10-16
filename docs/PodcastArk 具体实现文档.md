# PodcastArk 具体实现文档

> 版本：v1.5（五次修正稿，待检阅）
> 状态：已修正 v1.0–v1.4 的硬冲突、指标缺口、语义未定义项，并修正延迟指标的索引语义与状态机、job_type 定义（R1–R4）
> 本文档是对《播客方舟 PodcastArk.md》（概念）与《PodcastArk 的 vibe coding 架构规格书.md》（架构规格）的落地实现计划，约定未来所有代码的目录结构、接口契约、分阶段顺序与验收标准。

---

## 修订记录

### v1.0 → v1.1 → v1.2 → v1.3

已修正项见前几版（H1–H17、M1–M8、N1–N16、E1–E7、P1–P12、C1–C3），此处不再重复。核心结论：契约驱动、模块化单体、事件轻量化、`jump_url` 统一、`vector_embeddings` 通用向量表、`episode_index`+`segment_index` 双索引、双延迟指标。

### v1.3 → v1.4（本轮）

| 编号 | 修正点 | 决策 |
| --- | --- | --- |
| Q1 | `discovered_at` 列不存在 | 延迟基准改用 `episodes.created_at`（其语义即"首次发现入库时刻"） |
| Q2 | 回滚到 `TRANSCRIBING` 会重复转写 | 保持 `TRANSCRIBED`，仅 job 置 FAILED + `job_type=PUBLISH_EVENT` 重试（只重发不重转） |
| Q3 | `episodes.status=FAILED` 触发条件未定义 | `processing_jobs` 重试耗尽（默认 3 次）后置 `FAILED` |
| Q4 | `episode_index.topic_ids` 来源 | 取该集所有 segment 的 `topic_ids` 去重并集 |
| Q5 | 双延迟指标可能恒等 | `metadata_indexed_at` 由 collector 写、`full_indexed_at` 由 indexer 写 |
| Q6 | `topics.embedding_id` 迁移顺序 | 弱外键不强制 FK；先建 topics 再建 vector_embeddings，analyzer 回填 |
| Q7 | 两索引别名切换窗口 | 共用版本号 `vN`，`_aliases` 单请求同步切两个别名 |

### v1.4 → v1.5（本轮）

| 编号 | 修正点 | 决策 |
| --- | --- | --- |
| R1 | `metadata_indexed_at` 交给 collector 导致指标失效 | 改由 indexer 分两阶段写：先写 `episode_index` → 更新 `metadata_indexed_at`，再写 `segment_index` → 更新 `full_indexed_at` |
| R2 | `job_type` 枚举未定义 | 定 `{COLLECT, DOWNLOAD, TRANSCRIBE, ANALYZE, INDEX, PUBLISH_EVENT}` |
| R3 | `PUBLISH_EVENT` 重试缺原始事件 | 从 MySQL 重建 payload，不重放历史事件 |
| R4 | `DISCOVERED`/`QUEUED` 设置时机 | collector 建集置 `DISCOVERED`，发事件成功置 `QUEUED` |

#### v1.5 补充（语义优化，非阻塞）

| 编号 | 修正点 | 决策 |
| --- | --- | --- |
| S0 | R1 两阶段同源于 indexer，间隔仅毫秒~秒级 | 保留现状，§3.1 注明"两指标允许数值接近，语义分别代表元数据/片段索引阶段" |
| S1 | collector 不写 ES，元数据随整条流水线才可搜 | §4.2 注明设计取舍；如需秒级可搜则改为 collector 直写 `episode_index` |
| S2 | `PUBLISH_EVENT` 耗尽置集 FAILED 会误标 | 该 job 耗尽不置集 FAILED，保持 `TRANSCRIBED`，看板标注"事件发布失败" |

---

## 0. 实现总原则

1. **契约驱动**：`openapi.yaml`、`events/*.json`、`models.py`、`types.ts` 是唯一事实源，三端对齐。
2. **模块化单体，不拆微服务**：FastAPI 单体 + `collector/transcriber/analyzer/indexer` 独立 Worker 进程，不暴露 HTTP，经事件与共享存储协作。
3. **先接口、后 Mock、再真实实现**。
4. **不编造数据**：真实数据只来自转写；LLM 只抽取/组织；Mock 用 `X-Mock` 头标识。
5. **证据闭环**：观点带原文证据 + `segment_id` + `start_ms/end_ms` + `jump_url`；证据不足 `insufficient_evidence=true`。
6. **推荐必有理由**。
7. **先打通最小闭环再扩展**。

---

## 1. 架构边界：模块化单体 + 独立 Worker

```
                    ┌──────────────────────────────────────────────┐
                    │        FastAPI 模块化单体（services/api）        │
                    │  routers → services → providers / clients      │
                    └───┬──────────┬──────────┬──────────┬──────────┘
                        │          │          │          │
        ┌───────────────▼──┐  ┌────▼─────┐ ┌──▼──────┐ ┌─▼────────┐
        │  MySQL / Redis   │  │Elasticsearch│ Kafka │   MinIO/HDFS │
        └──────────────────┘  └───────────┘ └────────┘ └───────────┘
                        ▲
                        │ 事件（轻量 payload）
   ┌────────┬───────────┼───────────┬───────────┐
   │        │           │           │           │
 collector transcriber analyzer   indexer   spark(离线)
```

| 进程 | 输入 | 输出 | 状态写入 |
| --- | --- | --- | --- |
| `services/api` | HTTP | JSON 响应 | 读 MySQL/ES/Redis；发 `user.event` |
| `services/collector` | 定时 RSS | `discovered` 事件 + MySQL | 建/更新 Episode（DISCOVERED→QUEUED） |
| `services/transcriber` | `discovered` | Segment + `transcribed` 事件 | 直写 MySQL（DOWNLOADING→TRANSCRIBED） |
| `services/analyzer` | `transcribed` | 向量/主题/观点 + `analyzed` 事件 | 直写 MySQL（ANALYZING） |
| `services/indexer` | `analyzed` | ES 文档 + `index.updated` 事件 | 直写 MySQL（INDEXED + 双时间戳，分两阶段，见 §6） |
| `jobs/spark` | HDFS/Parquet | Parquet + 全量重建索引 | — |

**关键约定**：大对象不入事件；状态推进由 worker 直写 MySQL，看板读 MySQL；在线 indexer 增量 / Spark 全量重建 + `_aliases` 原子切换，禁止并发写同一物理索引。

---

## 2. 仓库目录结构（最终态）

```text
podcastark/
├── docs/
│   ├── design/                      # 规划与规格（本文档）
│   └── generated/                   # 生成文档（experiments 等）
├── packages/
│   └── contracts/
│       ├── openapi.yaml
│       ├── events/{episode_discovered, episode_transcribed, segment_analyzed, index_updated, job_failed, user_event}.json
│       ├── models.py
│       └── types.ts
├── services/
│   ├── api/app/
│   │   ├── main.py / config.py / deps.py
│   │   ├── db/  models/  schemas/  routers/
│   │   ├── services/{protocols.py, search_service.py, recommend_service.py, opinion_service.py, graph_service.py, playlist_service.py, qa_service.py}
│   │   ├── providers/  clients/  mock/
│   │   └── tests/
│   ├── collector/  transcriber/  analyzer/  indexer/
├── jobs/spark/{clean_transcripts, topic_clustering, trend_analysis, recommendation_features, index_builder}.py
├── apps/web/src/{pages, components, stores, api, types, mock-ui}
├── infra/{docker-compose.yml, mysql/init.sql, es/mappings.json, kafka/topics.sh, spark/}
├── scripts/{seed, experiments, util, mock}
├── .env.example
└── README.md
```

---

## 3. 契约层（Phase 0 产出）

### 3.1 `openapi.yaml`

- 前缀 `/api/v1`；错误信封 `detail`；Mock 用 `X-Mock` 头。
- **`jump_url` 格式**：`/episode/{episode_id}?t={floor(start_ms/1000)}`。
- 关键 schema：

| Schema | 关键字段 |
| --- | --- |
| `SearchResponse` | `query, mode, took_ms, total, page, page_size, has_next, items[]` |
| `SearchHit` | `segment_id, episode_id, podcast_id, episode_title, podcast_title, text, highlight, start_ms, end_ms, audio_url, jump_url, topics[{id,name}], scores, reason` |
| `RecommendationsResponse` | `sections[{type,title,items[]}]` |
| `RecommendationItem` | `item_type, episode_id?, segment_id?, title, reason, score, start_ms?, end_ms?, jump_url?` |
| `OpinionResponse` | `topic_id, topic_name, insufficient_evidence, insufficient_evidence_reason?, stances[]` |
| `Claim` | `claim_id, claim_text, evidence_text, stance, confidence, segment_id, episode_title, start_ms, end_ms, jump_url` |
| `PlaylistResponse` | `playlist_id, title, total_duration_min, items[{order,segment_id,episode_title,start_ms,end_ms,summary,reason}]` |
| `QAResponse` | `answer, confidence, insufficient_evidence, insufficient_evidence_reason?, citations[]` |
| `AdminStats` | `podcasts, episodes, segments, audio_hours, indexed_segments, processing_jobs{}, search_latency_p95_ms, metadata_index_delay_sec, full_index_delay_sec` |
| `TopicGraph` | `nodes[], edges[]` |
| `ExperimentSearchResponse` | `experiment_id, query, modes[{mode, recall_at_10, mrr, ndcg, latency_ms}]` |

- `insufficient_evidence_reason ∈ {INSUFFICIENT_CLAIMS, LOW_CONFIDENCE, NO_CITATIONS}`，仅 `insufficient_evidence=true` 时返回。
- **两个延迟指标基准（写入字段 description，修正 Q1/R1）**：
  - `metadata_index_delay_sec = metadata_indexed_at - created_at`
  - `full_index_delay_sec = full_indexed_at - created_at`
  - 其中 `episodes.created_at` 语义即"该 episode 首次发现并入库的时刻"（discovered 语义），不再单独设 `discovered_at` 列。
  - **语义（R1）**：两者均度量 **ES 索引可见延迟**——`metadata_index_delay_sec` 度量"发现→元数据文档写入 `episode_index` 并可被搜索"（由 indexer 先写元数据文档时更新 `metadata_indexed_at`）；`full_index_delay_sec` 度量"发现→全部 segment+向量文档写入 `segment_index` 并可被搜索"（由 indexer 写完片段后更新 `full_indexed_at`）。
  - **注（S0）**：两阶段同源于 indexer 的同一批任务，实际间隔仅几百毫秒到秒级，故两指标**允许数值接近**；其语义分别代表"元数据索引阶段"与"片段索引阶段"，不承诺物理时刻差。

### 3.2 `events/*.json`

事件包外壳 `additionalProperties:false`，payload 轻量：

| event_type | payload 关键字段 |
| --- | --- |
| `EpisodeDiscovered` | `episode_id, podcast_id, guid, title, audio_url, published_at, duration_sec?` |
| `EpisodeTranscribed` | `episode_id, language, segment_count, transcript_path, transcribe_ms` |
| `SegmentAnalyzed` | `episode_id, analyzed_segment_ids[], topic_ids[], summary_ref, chapters[]` |
| `IndexUpdated` | `episode_id, indexed_segments, index_name, took_ms` |
| `JobFailed` | `episode_id, job_type(枚举见 §4.1), job_id, error, retry_count, stack_trace` |
| `UserEvent` | `user_id, episode_id?, segment_id?, event_type, position_ms, created_at` |

- `duration_sec` **可选**：RSS 可能不提供时长，transcriber 下载后回填。
- `claims` 不进事件，analyzer 直接落 MySQL `claims` 表。

### 3.3 `models.py`（Pydantic）

- 泛型事件 `BaseEvent[T]` + 具体 payload：`EpisodeDiscoveredPayload / EpisodeTranscribedPayload / SegmentAnalyzedPayload / IndexUpdatedPayload / JobFailedPayload / UserEventPayload`。
- 其余与 openapi schema 一一对应（`TopicRef{id,name}`、`Claim`、`AdminStats`、`ExperimentSearchResponse` 等）。

### 3.4 `types.ts`

- 由 openapi 经 `openapi-typescript` 生成；`models.py` 经 `datamodel-code-generator` 生成；事件 payload 手写对齐 JSON Schema。
- CI 校验三端同步（`tsc --noEmit` + Pydantic 序列化断言）。

### 3.5 内部 Protocol

定义于 `services/api/app/services/protocols.py`：`EmbeddingProvider / LLMProvider / CollectorService / TranscriberService / SearchService / RecommendationService / OpinionService / GraphService`（与 spec 5.x 一致）。

---

## 4. 数据模型与存储

### 4.1 MySQL（SQLAlchemy + Alembic）

- 表：`podcasts / episodes / segments / topics / segment_topics / claims / processing_jobs / users / user_interests / listen_events / vector_embeddings`。
- **schema 权威**：全部由 **Alembic migration** 定义；`infra/mysql/init.sql` 仅作首次迁移快照（注释注明"仅供首建参考，变更走 Alembic"）。
- **增量补充列**（不重命名 spec 既有列）：

| 表 | 新增列 | 用途 |
| --- | --- | --- |
| `podcasts` | `license_status`, `allowed_for_processing` | 版权边界 |
| `episodes` | `metadata_indexed_at`, `full_indexed_at` | 索引新鲜度拆分 |
| `claims` | `confidence_raw FLOAT NULL` | LLM 弱先验 |

> 说明（P3）：v1.1 曾提出 `segments.embedding_ref/embedding_dim` 扩展列，**v1.2 起已废弃**，segment 向量统一走 `vector_embeddings`。
> 说明（Q1）：`episodes.created_at` 语义即"首次发现入库时刻"（discovered 语义）；不新增 `discovered_at`，延迟指标统一以 `created_at` 为基准。

- 状态枚举：`episodes.status ∈ {DISCOVERED, QUEUED, DOWNLOADING, TRANSCRIBING, TRANSCRIBED, ANALYZING, INDEXED, FAILED}`；`processing_jobs.status ∈ {PENDING, RUNNING, SUCCESS, FAILED, RETRYING}`；`processing_jobs.job_type ∈ {COLLECT, DOWNLOAD, TRANSCRIBE, ANALYZE, INDEX, PUBLISH_EVENT}`（修正 R2）；`claims.stance ∈ {SUPPORT, OPPOSE, NEUTRAL, MIXED}`。
- **`episodes.status = FAILED` 触发条件（修正 Q3）**：`processing_jobs` 配套重试次数耗尽（默认 3 次，可配）后，才把 `episodes.status` 置 `FAILED`；未耗尽前 Episode 保持原状态，仅 job 在 `FAILED↔RETRYING` 间流转，避免看板出现"Episode 停在中间态、job 已 FAILED"的困惑。
- **ID 生成**：`podcast_id`/`episode_id` 首次发现 UUID、后续按 `guid` 复用；`segment_id = f"{episode_id}_seg{n}"`（同 transcript + 固定分段参数下确定）；`claim_id/topic_id` = sha1 截断（同 run 内稳定，跨 run 不稳定，重跑软删旧 claims）。
- **`vector_embeddings` 表**：

  ```text
  id VARCHAR(64) PK          -- = f"{kind}_{ref_id}"，确定性生成
  ref_id VARCHAR(64) NOT NULL
  kind ENUM('SEGMENT','TOPIC') NOT NULL
  dim INT NOT NULL           -- 1024
  model VARCHAR(64)          -- bge-m3
  embedding BLOB NOT NULL    -- float32 小端二进制 numpy.tobytes()，非 base64/JSON
  created_at DATETIME
  UNIQUE KEY uq_ref (ref_id, kind)
  ```

- **`topics.embedding_id`（迁移顺序，修正 Q6）**：
  - `topics.embedding_id`（spec 既有列）= `vector_embeddings.id`（`f"TOPIC_{topic_id}"`）。
  - **弱外键，不强制 FK 约束**，避免 topic 与 vector 的写入顺序耦合。
  - Alembic 迁移顺序：`topics`（spec 既有，含 `embedding_id`）→ 新增 `vector_embeddings`；topic 先建，**analyzer 阶段生成主题向量后回填 `topics.embedding_id`**（此前为 NULL）。

### 4.2 Elasticsearch（两个索引，统一版本号别名切换）

**① `episode_index`**（节目/单集元数据）：

```json
{
  "mappings": {
    "properties": {
      "episode_id": { "type": "keyword" },
      "podcast_id": { "type": "keyword" },
      "title": { "type": "text", "analyzer": "ik_max_word", "fields": { "keyword": { "type": "keyword" } } },
      "description": { "type": "text", "analyzer": "ik_max_word" },
      "author": { "type": "text" },
      "category": { "type": "keyword" },
      "topic_ids": { "type": "keyword" },
      "published_at": { "type": "date" },
      "duration_sec": { "type": "integer" },
      "audio_url": { "type": "keyword", "index": false }
    }
  }
}
```

**② `segment_index`**（片段 + 向量）：

- spec 2.2 映射为基础，`text_vector` 为 `dense_vector dims=1024 index=true similarity=cosine`。
- **topics 字段口径**：`topic_ids`（keyword 数组）为**权威字段**；`topics`（名称数组）仅展示冗余，API 返回 `SearchHit.topics:{id,name}[]` 时一律用 `topic_ids` join MySQL `topics` 取 name，不依赖 ES 两个数组的索引位置对齐。

**别名切换（修正 Q7）**：

- 两个索引**共用同一版本号 `vN`**（如 `episode_index_v3` + `segment_index_v3`）。
- 全量重建后，通过 `_aliases` API **单请求**完成对 `episode_index` 与 `segment_index` 两个别名的 `remove vN-1 + add vN`，保证原子、无"新 episode 已上线、旧 segment 还在用"的窗口。

**写入职责与可见性（S1）**：`episode_index` 元数据文档由 **indexer** 在收到 `analyzed` 后写入（与 `segment_index` 同一批）；collector 不写 ES。故新发现的 episode 在被 indexer 索引前，标题/作者等元数据虽已在 MySQL，但不可被 ES 搜索——这是"元数据随整条流水线进入 ES"的设计取舍。若后续要求元数据秒级可搜，则改为 collector 直写 `episode_index`（`metadata_indexed_at` 也随之由 collector 更新）。

### 4.3 Redis

缓存热点搜索/推荐、拓扑/趋势聚合；任务节流与去重锁。

### 4.4 Kafka topics（6 条）

| Topic | 生产者 | 消费者 |
| --- | --- | --- |
| `podcast.episode.discovered` | collector | transcriber |
| `podcast.episode.transcribed` | transcriber | analyzer / spark |
| `podcast.segment.analyzed` | analyzer | indexer |
| `podcast.index.updated` | indexer | api/看板 |
| `podcast.job.failed` | 所有 worker | 管理后台 |
| `podcast.user.event` | api | spark/推荐 |

### 4.5 对象存储路径与 URI 语义

| 数据 | 存储 | 事件字段值 |
| --- | --- | --- |
| 原始音频 | MinIO | `audio_url`（https） |
| 转写全文 | HDFS/MinIO | `transcript_path = hdfs:///podcastark/transcripts/{episode_id}.json` 或 `minio://podcastark/transcripts/{episode_id}.json` |
| 摘要 | MySQL/MinIO | `summary_ref = mysql://episodes/{episode_id}#summary` 或 `minio://podcastark/summaries/{episode_id}.json` |
| 向量 | MySQL `vector_embeddings` | 不在事件中 |
| Parquet | HDFS | 不在事件中 |

---

## 5. API 模块化单体：接口与 Mock

### 5.1 分层与 Mock

`router → service(Protocol) → provider/client`，Mock 经 `config.BACKENDS.*` 或全局 `APP_MOCK` 切换，响应头 `X-Mock: true`；Mock 集中于 `services/api/app/mock/`。

### 5.2 端点清单

| 模块 | 端点 |
| --- | --- |
| 搜索 | `GET /search?q&mode&top_k&topic_ids&podcast_id&date_from&date_to&page` |
| 推荐 | `GET /recommendations/home?user_id` |
| 单集 | `GET /episodes/{id}`, `GET /episodes/{id}/transcript` |
| 知识探索 | `GET /topics/{id}/graph?depth`, `GET /topics/{id}/trend?range`, `GET /topics/{id}/opinions` |
| 播放清单 | `POST /playlists/generate` |
| 问答 | `POST /qa/ask` |
| 后台 | `GET /admin/stats`, `GET /admin/jobs`, `POST /admin/jobs/{id}/retry`, `GET /admin/experiments/search?experiment_id=` |

- `GET /admin/experiments/search?experiment_id=<optional>`：缺省返回最新一次实验；无结果返回空数组（非 404）。

### 5.3 真实实现要点

`SearchService`(§7.1)、`RecommendationService`(§7.3)、`OpinionService`(§7.4)、`GraphService`、`PlaylistService`、`QAService`。

### 5.4 版权合规

collector 校验授权写 `license_status/allowed_for_processing`；transcriber 下载前**二次校验**；短片段展示；collector 设 UA、遵守 Retry-After、单 feed 限速（写入 `docs/generated/data-pipeline.md`）。

---

## 6. 独立 Worker：接口与事件流

| Worker | 步骤 | 状态/时间戳写入 |
| --- | --- | --- |
| collector | 拉 RSS → 校验授权 → GUID 去重 → 建/更新 Episode（置 `DISCOVERED`）→ 发 `discovered` 成功置 `QUEUED` | 直写 MySQL（DISCOVERED→QUEUED，不写 ES 时间戳） |
| transcriber | 消费 → 二次查授权 → DOWNLOADING → FFmpeg+faster-whisper → 分段 → 存 Segment → TRANSCRIBED → 发 `transcribed` | 直写 MySQL（DOWNLOADING→TRANSCRIBED） |
| analyzer | 消费 → ANALYZING → embedding+主题+观点 → 存 vector_embeddings/topics/segment_topics/claims → 发 `analyzed` | 直写 MySQL（ANALYZING）；回填 `topics.embedding_id` |
| indexer | 消费 → 分两阶段：①写 `episode_index` 元数据文档→更新 `metadata_indexed_at`；②写全部 `segment_index` 文档→更新 `full_indexed_at` → 发 `index.updated` → INDEXED | 直写 MySQL（INDEXED + 双时间戳） |

**组装文档细节（修正 Q4）**：

- 组装 `segment_index` 文档时，每段携带该 segment 的 `topic_ids` 与名称。
- 组装 `episode_index` 文档时，`topic_ids` 取该 episode 下**所有 segment 的 `topic_ids` 去重并集**（不得只取首段）。

**状态与重试口径（修正 Q2/Q3）**：

- `episodes.status` 无 `RETRYING`；重试由 `processing_jobs` 承载（`FAILED→RETRYING→RUNNING→SUCCESS|FAILED`），job 成功后再推进 Episode。
- **发布失败（Q2/R3）**：transcriber 已完成转写、写 MySQL 成功后，若发 `transcribed` 事件失败——**保持 `episodes.status = TRANSCRIBED`**（不回滚，避免重复转写），仅将当前 `processing_jobs` 置 `FAILED`，并新增 `job_type=PUBLISH_EVENT` 的**发布重试任务**（只重发事件、不重跑 Whisper）。重试幂等（按 `event_id` 去重）。**该重试的 payload 从 MySQL 重新组装**（`episode_id/language/segment_count/transcript_path/transcribe_ms` 均已落库），不重放历史事件，故 `processing_jobs` 无需额外存储事件内容。
- **FAILED（Q3）**：`processing_jobs` 重试耗尽（默认 3 次）后才置 `episodes.status = FAILED`。
- **PUBLISH_EVENT 特殊口径（S2）**：`job_type=PUBLISH_EVENT` 的 job 重试耗尽时，Episode **不置 `FAILED`**，保持 `TRANSCRIBED`（转写文本、Segment、向量均已成功落库），仅在管理看板标注"事件发布失败"，由人工/定时器重发。
- **进阶（Phase 3 可选）**：引入 outbox 表（本地事务写业务 + outbox 事件，后台投递器异步发 Kafka），彻底消除"写库成功、发事件失败"窗口。

---

## 7. 核心算法实现细节

### 7.1 混合检索

- `keyword`：ES `multi_match` BM25；`semantic`：`knn`；`hybrid`：RRF `score(d)=Σ 1/(60+rank_r+1)`（rank 从 0 计）。
- `reason`：`"语义匹配 · mm:ss–mm:ss"` / `"关键词匹配 · mm:ss–mm:ss"`。
- **分页与 total**：`total = min(ES 命中数, RRF 候选池大小)`（候选池默认 `top_k*2`）；`has_next = page*page_size < total`；深度分页需扩大候选池（`num_candidates`）。
- 过滤：`topic_ids`（精确）、`podcast_id`、`date range`。

### 7.2 转写分段

spec 6.2 语义窗口（20–60s，重叠 2s）；`segment_id = f"{episode_id}_seg{n}"`，同 transcript + 固定参数下确定；重跑按 `segment_id` 覆盖。

### 7.3 推荐

- `user_interest_vector = normalize(Σ weight·topic_embedding)`（`vector_embeddings(kind=TOPIC)`）。
- `quality_score = 0.4·播放完成率 + 0.3·收藏率 + 0.3·时效`（仅行为后启用，不含 ASR 置信度）。
- 冷启动 `cosine_sim`；有行为后 `0.5·content_sim + 0.3·user_topic_weight + 0.2·quality_score`；MMR 多样性。
- 每条带 `reason` + 片段带 `start_ms/end_ms/jump_url`。

### 7.4 观点抽取与对比

- `extract_claims` 返回 `{claim_text, evidence_text, stance, confidence_raw}`（`confidence_raw` 弱先验，落 `claims.confidence_raw`）。
- `confidence = 0.4·检索相关度 + 0.35·证据覆盖率 + 0.25·self-consistency`；检索相关度权重固定 0.4（硬约束），self-consistency 缺失并入证据覆盖率（0.35→0.60）。
- 聚合：按 stance 分组，LLM 生成 `summary`。
- `insufficient_evidence=true, reason=INSUFFICIENT_CLAIMS` 当有效 claims（confidence≥0.5）< 2。

### 7.5 播放清单与问答

- 播放清单：语义检索 + 贪心拼时长，每段 summary/reason。
- 问答：RAG → `answer_with_citations` → citations。
- `confidence = 0.4·检索分均值 + 0.4·引用覆盖率 + 0.2·证据充足度`。
- **`insufficient_evidence_reason` 优先级**：`NO_CITATIONS > LOW_CONFIDENCE`。

---

## 8. 前端页面与数据流

前端只调后端 API；`mock-ui/` 仅放 UI 演示数据（不含业务字段）。

| 页面 | 路由 | 接口 |
| --- | --- | --- |
| 首页 | `/home` | `/recommendations/home` |
| 搜索页 | `/search` | `/search` |
| 单集详情 | `/episode/:id` | `/episodes/:id`, `/episodes/:id/transcript` |
| 知识探索 | `/explore` | `/topics/:id/graph\|trend\|opinions` |
| 播放清单 | `/playlist/:id` | `/playlists/generate` |
| 数据中心 | `/admin/dashboard` | `/admin/stats`, `/admin/jobs` |

- **跳转统一走 `jump_url`**：解析出 `episode_id`+`t`，`player.seekTo(t)`+`play()`+`highlight(segment_id)`，不各自拼 URL。
- `insufficient_evidence_reason` 差异化文案；`topics:{id,name}[]` 由 API 补齐。
- **Phase 1 播放器验收**：能 `seekTo` 并更新进度/高亮 + 播 1–2 分钟真实短音频；缺音频 `audio_url` 可为空显示"演示音频不可用"。

---

## 9. 离线 Spark 任务

| 任务 | 输入 | 输出 |
| --- | --- | --- |
| `clean_transcripts.py` | 原始 segment | 清洗后 segment |
| `topic_clustering.py` | embedding+text | 聚类标签 |
| `trend_analysis.py` | segment+topic+date | 主题趋势 |
| `recommendation_features.py` | listen_events | 用户兴趣权重 |
| `index_builder.py` | 分析结果 | ES 新索引 + 别名切换（全量重建，共用 vN） |

在线 indexer 增量 / Spark 全量重建 + `_aliases` 单请求原子切换（episode_index、segment_index 共用版本号 vN），禁止并发写同物理索引。

---

## 10. 分阶段实施计划

- **Phase 0 契约层**：锁五项决策；产出契约 + Alembic 初版 + infra；接入 codegen/CI。
- **Phase 1 Mock 全链路**：router+Mock、6 页面、pipeline_demo、真实短音频。
- **Phase 2 真实最小闭环**：1 集 RSS→转写→分段→embedding→MySQL/ES→双模式检索跳转。
- **Phase 3 核心功能**：混合检索 + 推荐 + 转写高亮 + 看板。
- **Phase 4 创新功能**：观点碰撞 + 图谱 + 清单 + 问答。
- **Phase 5 实验（五组）**：检索、推荐、分布式、增量、转写。实验 CLI 写结果，`GET /admin/experiments/search` 只读；报告落 `docs/generated/experiments.md`。

---

## 11. 关键约束与合规清单

- [ ] 搜索三模式；hybrid = BM25 + kNN + RRF（常数 60，rank 从 0 计）。
- [ ] 推荐带 `reason`；片段带时间定位 + `jump_url`。
- [ ] 观点 claim 带证据 + 时间戳 + `jump_url`；证据不足 `insufficient_evidence=true` + reason。
- [ ] 问答 reason 优先级 `NO_CITATIONS > LOW_CONFIDENCE`。
- [ ] 不编造；Mock 用 `X-Mock` 头。
- [ ] 模块化单体 + 独立 Worker。
- [ ] 接口 → Mock → 真实实现。
- [ ] 契约严格对齐；`jump_url` 统一；`topic_ids` 权威、name API join。
- [ ] 事件 payload 轻量；`downloaded` 已删；向量/全文不入 Kafka。
- [ ] indexer 增量 / Spark 全量 + `_aliases` 单请求原子切换（两索引共用 vN）。
- [ ] `vector_embeddings` 确定性 ID + 联合唯一键；embedding float32 BLOB。
- [ ] 两个索引 `episode_index`/`segment_index`；双延迟基准 `now - created_at`。
- [ ] 发布失败不重转（`PUBLISH_EVENT` 重试）；`FAILED` 仅在重试耗尽后置位；`PUBLISH_EVENT` 耗尽不置集 FAILED（S2）。
- [ ] 版权：collector 首查 + transcriber 二次校验；采集规范（UA/Retry-After/限速）。

---

## 12. 决策基线（五项决策，Phase 0 锁定，待最终确认）

| 决策 | 默认基线 | 备选 / 降级 |
| --- | --- | --- |
| 语言 | 中文（IK） | 英文 standard/english + 英文 Embedding |
| Embedding | `BAAI/bge-m3` 1024 维（本地） | OpenAI 强制 `dimensions=1024` |
| LLM | OpenAI 兼容接口（DeepSeek/Qwen/Ollama） | 无 key 降级 |
| Whisper/GPU | 无 GPU 用 `small`/`base`，先测速 | 有 GPU 用 `large-v3` |
| 规模 | 原型 10–20 集，第一版 100–300 集 | 依测速调整 |

**无 LLM key 降级**：搜索/推荐/图谱/趋势/看板可用；摘要抽取式；主题关键词+聚类；观点总结与问答返回 `insufficient_evidence=true`。无 GPU 用 CPU 小模型。

---

## 13. 验收标准（总览）

- 平台 Docker Compose 可运行。
- 一条真实管线端到端：RSS→转写→分段→embedding→分析→索引→检索→`jump_url` 跳转播放。
- 六大功能真实数据；观点/问答可溯源 + 时间戳。
- 数据中心真实任务状态 + 双索引延迟指标。
- `docs/generated/experiments.md` 记录五组实验量化结果。

---

> **本文档为 v1.5 五次修正稿。请检阅：R1–R4 的修正是否认可，§12 五项决策是否采用默认基线。确认后我从 Phase 0 契约层开始动手。**