# PodcastArk · 模块与接口契约

> **版本**：v1.0（对应 `PRODUCT.md` 双人分工）\
> **作用**：只约定**怎么连接**：仓库目录、数据模型、事件、索引、API、状态与修改规则。**业务功能、人员职责、验收目标见 [`PRODUCT.md`](./PRODUCT.md)**。\
> **原则**：开发前共同冻结契约；以下是目标规范，不代表代码已经实现。

## 1. 系统边界

```text
外部 RSS / 已授权音频
            ↓
A: Pipeline（Collector → GPU Transcriber → Analyzer → Spark）
            ↓
     MySQL + HDFS/Parquet + MinIO
            ↓
      Outbox → Kafka Events
            ↓
B: Indexer → Elasticsearch（节目索引 + 片段索引）
            ↓
B: FastAPI（搜索 / 推荐 / 观点 / 管理）
            ↓
B: Vue Web（五个页面 + 播放器）
```

- 两端通过**持久化数据 + 有版本的事件**交接；Kafka 事件只放引用和 ID，不放音频、向量或长篇转写。
- `services/api` 不直接触发长音频转写或 Spark 作业；FastAPI 查询只访问 MySQL / Elasticsearch / 已生成的分析结果。
- 索引维护只由 `services/indexer` 执行；前端只调用 FastAPI，不直连数据库、Kafka 或 Elasticsearch。
- 数据资产的主存储：MySQL 管结构化记录与任务；HDFS/Parquet 管转写与 Spark 产物；MinIO 管授权音频；ES 管可重建的搜索索引。

## 2. 仓库目录（一行一个文件或文件夹）

```text
podcastark/
├── PRODUCT.md
├── contract.md
├── README.md
├── .env.example
├── compose.yaml
├── services/
│   ├── pipeline/
│   │   ├── collector.py
│   │   ├── transcriber.py
│   │   ├── analyzer.py
│   │   ├── publisher.py
│   │   └── common/
│   ├── indexer/
│   │   ├── worker.py
│   │   └── mappings/
│   └── api/
│       ├── app/
│       │   ├── main.py
│       │   ├── routers/
│       │   ├── services/
│       │   └── schemas/
│       └── tests/
├── jobs/
│   └── spark/
│       ├── clean_transcripts.py
│       ├── topic_clustering.py
│       └── trend_analysis.py
├── apps/
│   └── web/
│       └── src/
│           ├── pages/
│           ├── components/
│           ├── api/
│           └── stores/
├── packages/
│   └── contracts/
│       ├── openapi.yaml
│       └── events.schema.json
├── infra/
│   ├── data/
│   └── search/
├── migrations/
├── scripts/
│   ├── experiments/
│   └── demo/
└── docs/
    ├── plans/
    │   └── completed/
    ├── generated/
    └── failures.md
```

**说明**：`packages/contracts` 的 OpenAPI 和 JSON Schema 定义跨模块协议；数据库 schema 以 `migrations/` 中的 Alembic 迁移为准。`PRODUCT.md`/本文件不再复制完整类型定义。

## 3. 统一数据约定

- ID 一律字符串 UUID（`podcast_id/episode_id/segment_id/topic_id/event_id`）；时间用 UTC ISO 8601；音频相对位置统一**整数毫秒** `start_ms/end_ms`，且 `0 <= start_ms < end_ms`。
- `episodes.created_at` 为**第一次入库时间**；`published_at` 为 RSS 发布时间；前者用于处理延迟，后者用于主题趋势。
- `transcript_revision` 从 1 开始；每次重转写递增；`segment_id` 必须与 revision 绑定并保持稳定。旧版本可留档，但在线搜索只返回当前有效版本。
- 授权状态 `UNKNOWN | PERMITTED | RESTRICTED | DENIED`；默认 `allowed_for_processing=false`。无有效许可不得进入下载/转写流程。
- 来源地址为 `source_audio_url`；内网/私有对象为 `audio_object_uri`；浏览器通过 API 获取有权限的 `playback_url`，三者不可混用。
- 每个可检索片段须保留节目、原文、起止时间与转写版本；观点必须能够引用真实片段，LLM 不可补造原文。

### 3.1 关系表（必要字段）

| 表 | 必须字段（其他字段由迁移补充） | 定位 |
| --- | --- | --- |
| `podcasts` | `id,rss_url,title,license_status,allowed_for_processing` | 播客频道 |
| `episodes` | `id,podcast_id,guid,title,published_at,created_at,status,transcript_revision,source_audio_url,audio_object_uri,summary,metadata_indexed_at,full_indexed_at` | 单集与任务进度 |
| `segments` | `id,episode_id,transcript_revision,ordinal,start_ms,end_ms,text,is_active` | 时间戳片段 |
| `vector_embeddings` | `kind,ref_id,model,dim,embedding` | 片段及主题向量；BGE-M3 基线为 1024 维 |
| `topics` | `id,name,kind,clustering_run_id?` | 稳定主题与聚类结果区分 |
| `segment_topics` | `segment_id,topic_id` | 片段主题归属 |
| `topic_trends` | `topic_id,period,episode_count,segment_count,run_id` | Spark 趋势结果 |
| `processing_jobs` | `id,episode_id,job_type,status,attempt,max_attempts,error_code` | Worker 状态与重试 |
| `outbox_events` | `event_id,event_type,aggregate_id,payload,published_at` | 可靠事件投递 |
| `processed_events` | `consumer_name,event_id` | 消费幂等去重 |
| `propositions` | `id,topic_id,text` | 观点对应的明确命题 |
| `claims` | `id,proposition_id,segment_id,evidence_text,stance` | 有原文证据的观点 |
| `user_interests` | `session_id,topic_id,weight` | 匿名兴趣冷启动 |

- `vector_embeddings.embedding`：little-endian float32 BLOB；唯一键 `(kind,ref_id,model)`；禁止混用维度/模型版本。
- `topics.kind` 区分 `STABLE`（趋势统计标签）和 `CLUSTER`（一次聚类生成，带 `clustering_run_id`）；聚类编号不能直接用于跨期趋势。
- 需要重复构建索引时，ES 只是派生数据；MySQL/HDFS 是可重建来源。

## 4. 事件与任务契约（A → B）

事件公共信封：

```json
{
  "event_id": "uuid",
  "event_type": "EpisodeReady",
  "schema_version": 1,
  "episode_id": "uuid",
  "occurred_at": "2026-10-18T00:00:00Z",
  "payload": { "transcript_revision": 1 }
}
```

| 事件 / Topic | 触发条件 | 下游动作 |
| --- | --- | --- |
| `EpisodeDiscovered` / `podcast.episode.discovered` | Episode 已入 MySQL，Outbox 同事务提交 | B 索引标题、简介等元数据；不等 GPU 转写 |
| `EpisodeReady` / `podcast.episode.ready` | 当前 revision 的片段、向量、主题和摘要均已持久化 | B 读取持久化数据，批量建立片段向量索引、补全单集主题 |
| `EpisodeFailed` / `podcast.episode.failed` | 上游内容任务达到最大重试次数 | B 看板显示失败；不得伪称内容已可检索 |

`event_id` 用于投递去重，**业务幂等**还需要 `(episode_id, transcript_revision, event_type)`。Producer 在同一 MySQL 事务写业务数据和 `outbox_events`，Publisher 异步发 Kafka；Consumer 成功完成幂等写入后再提交 Offset。事件可能重复投递，但不得重复跑 GPU 转写。

`episodes.status` 仅取 `DISCOVERED → QUEUED → TRANSCRIBING → ANALYZING → READY → INDEXED`，或处理失败后 `FAILED`。`READY` 表示 A 已完成、数据可供 B 索引；`INDEXED` 表示 B 验证当前 revision 的片段已可搜索。元数据先建索引不推进 `INDEXED`。失败重试状态只在 `processing_jobs` 里维护，事件投递失败不回滚已转写成功的数据。

**重转写规则**：先生成新 revision 的完整数据与索引，完成后切换 `is_active` 并下线旧 ES 文档；必须保证旧引用仍可追溯。模型升级引发向量维度变化时须创建新索引，不得向旧索引混写。

## 5. Elasticsearch 与可跳转播放契约

| ES 读别名 | 内容 | 关键字段 |
| --- | --- | --- |
| `episode_index` | 单集元数据（允许先于转写完成入库） | `episode_id,title,description,published_at,topic_ids` |
| `segment_index` | 当前版本片段的倒排/向量索引 | `segment_id,episode_id,transcript_revision,text,start_ms,end_ms,topic_ids,text_vector` |

- `text_vector`：当前基线 `BAAI/bge-m3`，1024 维，cosine；关键词查询使用 BM25，语义查询使用 kNN；混合检索使用 RRF `Σ 1/(60+rank)`，其中 **rank 从 1 开始**。
- 每个命中结果包含 `reason`、`start_ms/end_ms`、`jump_url`；`reason` 描述真实匹配方式，不生成虚构推荐原因。
- 统一跳转格式：`/episode/{episode_id}?t={floor(start_ms/1000)}&segment={segment_id}`。前端 `seekTo(t)` 并高亮指定 `segment_id`；旧链接只有 `t` 时按时间匹配片段。
- `metadata_indexed_at`：ES 元数据文档**可搜索时**写入；`full_indexed_at`：该 revision 的所有片段**可搜索时**写入。延迟分别减 `created_at`；未完成为 `NULL`，不得当作最终延迟。
- 全量重建应使用版本索引与读别名切换；重建期间禁止丢失增量写入。不能保证安全热切换时采用短维护窗口；不得把 ES `_aliases` 原子操作等同于 MySQL/Kafka 全局原子事务。

## 6. FastAPI 对外接口（统一前缀 `/api/v1`）

| 方法与路径 | 最小输入 | 主要输出 |
| --- | --- | --- |
| `GET /search` | `q,mode=hybrid,topic_ids?,podcast_id?,page=1,page_size=10` | `items[]`（片段+时间+理由）、`has_next, took_ms, total_is_exact` |
| `GET /recommendations/home` | `interests?,limit?` | 按手选兴趣推荐片段，或展示最新上线单集 |
| `POST /recommendations/home` | `activity,interests?,limit?` | 用近期搜索和收听记录推荐片段，每条结果含 `reason` |
| `GET /episodes/{id}` | `id` | 元数据、摘要、状态、章节 |
| `GET /episodes/{id}/transcript` | `id,revision?` | `segments[{segment_id,start_ms,end_ms,text}]` |
| `GET /episodes/{id}/playback` | `id` | `playback_url?,playback_available` |
| `GET /topics` | — | 主题列表 |
| `GET /topics/{id}/graph` | `id` | `nodes[],edges[]` |
| `GET /topics/{id}/trend` | `id` | `series[{period,episode_count,segment_count}]` |
| `GET /topics/{id}/opinions` | `id,proposition` | `claims[]`（每条含 `evidence_text,segment_id,stance,jump_url`）和 `insufficient_evidence` |
| `GET /admin/stats` | — | 处理数量、耗时、元数据/全文索引延迟 |
| `GET /admin/jobs` | — | 任务列表及失败原因 |

- 搜索 `mode ∈ {keyword,semantic,hybrid}`；Hybrid 的融合候选数不是全库准确命中数，故 `total_is_exact=false`，分页须避免宣称完整总数。
- 搜索和推荐的片段对象必须携带 `segment_id,episode_id,title,text,start_ms,end_ms,jump_url,reason`；`start_ms/end_ms` 单位不变。
- 观点比较先检索再抽取命题相关 claim，必须核对 `evidence_text` 属于对应片段原文。若不足则 `insufficient_evidence=true`，不得伪造反方观点。
- API 错误统一 `{"detail":{"code":"...","message":"..."}}`；Mock 响应包含 `X-Mock: true`，前端显式标记；正式实验不使用 Mock。

## 7. 联调与修改规则

1. **契约冻结优先**：两人先确认本文件，再各自实现；需要变更字段时，先 PR 修改 `contract.md`、OpenAPI/JSON Schema、Alembic，再改双方代码。统一接口由契约决定，禁止临时私改。
2. **清晰交付**：A 提供一组有来源/许可的真实播客样例、MySQL + HDFS + Kafka 数据与消费说明；B 使用对应数据完成索引、API 和页面，不修改上游算法或原始记录。
3. **集成检查**：至少测三种检索、按时间跳转、元数据先索引、重复事件不重复转写、断点恢复、观点证据不足和真实 Spark 作业结果。
4. **Git 约定**：功能完成后分批 commit，PR 合并到 `main`；`docs/plans/completed/` 只记录实际完成点；`docs/failures.md` 仅记录真实失败，不伪造。
5. **数据与安全**：`.env.example` 不含密钥；音频/模型权重不进 Git；保留来源许可；网页仅播放具备授权的音频，且不得泄漏私有对象地址。
