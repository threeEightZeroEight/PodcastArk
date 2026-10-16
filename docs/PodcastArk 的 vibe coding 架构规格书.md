#  **PodcastArk 的 vibe coding 架构规格书**

# 0. 总体架构

```text
[公开 RSS / 授权音频 / 用户行为]
        │
        ▼
[采集服务 Collector] ── Kafka: episode.discovered ──► [转写 Worker]
        │                                              │
        │                                              ▼
        │                                   [转写结果 / Segment]
        │                                              │
        │                                              ▼
        │                                   Kafka: episode.transcribed
        │                                              │
        ▼                                              ▼
[MySQL 业务库] ◄──── [分析 Worker / Spark 任务] ───► [Elasticsearch]
        │                     │
        │                     ▼
        │              [MinIO / HDFS / Parquet]
        │
        ▼
[FastAPI 应用服务] ── 搜索 / 推荐 / 观点 / 图谱 / 问答 / 管理看板
        │
        ▼
[Vue3 前端] 首页 · 搜索 · 知识探索 · 数据中心 · 播放器
```

推荐技术栈：

| 层        | 技术                                                         |
| --------- | ------------------------------------------------------------ |
| 前端      | Vue3 + Vite + Pinia + TypeScript + ECharts + Cytoscape + wavesurfer.js |
| API       | FastAPI + Pydantic + SQLAlchemy + JWT                        |
| 采集      | Python + feedparser + httpx + APScheduler/Celery Beat        |
| 消息      | Kafka                                                        |
| 转写      | faster-whisper + FFmpeg                                      |
| 存储      | MySQL / PostgreSQL、MinIO、HDFS/Parquet                      |
| 检索      | Elasticsearch 8.x，BM25 + dense_vector + RRF                 |
| 大数据    | PySpark、Spark Structured Streaming                          |
| Embedding | BGE-M3 / text-embedding-3-large，维度 1024                   |
| LLM       | OpenAI / DeepSeek / Qwen / Ollama，统一 LLMProvider          |
| 缓存      | Redis                                                        |
| 部署      | Docker Compose，后续可 K8s                                   |

---

# 1. 仓库结构：给 AI 直接生成

```text
podcastark/
  apps/
    web/                         # Vue3 前端
      src/
        pages/
        components/
        stores/
        api/
        types/
  services/
    api/                         # FastAPI 主服务
      app/
        main.py
        routers/
        services/
        models/
        schemas/
        deps.py
    collector/                   # RSS 采集
    transcriber/                 # Whisper 转写 Worker
    analyzer/                    # Embedding/摘要/主题/观点
    indexer/                     # 写 Elasticsearch
    recommender/                 # 推荐服务，可先作为 api 模块
  jobs/
    spark/
      clean_transcripts.py
      topic_clustering.py
      trend_analysis.py
      recommendation_features.py
  packages/
    contracts/
      openapi.yaml
      events/
      models.py
      types.ts
  infra/
    docker-compose.yml
    mysql/init.sql
    es/mappings.json
    kafka/topics.sh
  docs/
    architecture.md
    api.md
    data-pipeline.md
    experiments.md
```

---

# 2. 核心领域模型

三级数据结构必须固定：

```text
Podcast 频道
  └── Episode 单集
        └── Segment 音频片段
```

## 2.1 MySQL 表定义

```sql
CREATE TABLE podcasts (
  id VARCHAR(64) PRIMARY KEY,
  title VARCHAR(255) NOT NULL,
  author VARCHAR(255),
  description TEXT,
  rss_url VARCHAR(512) UNIQUE,
  category VARCHAR(128),
  image_url VARCHAR(512),
  language VARCHAR(16),
  created_at DATETIME,
  updated_at DATETIME
);

CREATE TABLE episodes (
  id VARCHAR(64) PRIMARY KEY,
  podcast_id VARCHAR(64) NOT NULL,
  guid VARCHAR(512) UNIQUE,
  title VARCHAR(512),
  description TEXT,
  audio_url VARCHAR(1024),
  duration_sec INT,
  published_at DATETIME,
  status ENUM('DISCOVERED','QUEUED','DOWNLOADING','TRANSCRIBING','TRANSCRIBED','ANALYZING','INDEXED','FAILED') DEFAULT 'DISCOVERED',
  created_at DATETIME,
  updated_at DATETIME,
  INDEX idx_podcast(podcast_id),
  INDEX idx_status(status)
);

CREATE TABLE segments (
  id VARCHAR(64) PRIMARY KEY,
  episode_id VARCHAR(64) NOT NULL,
  start_ms INT NOT NULL,
  end_ms INT NOT NULL,
  text TEXT NOT NULL,
  language VARCHAR(16),
  asr_confidence FLOAT NULL,
  created_at DATETIME,
  INDEX idx_episode(episode_id),
  INDEX idx_time(start_ms, end_ms)
);

CREATE TABLE topics (
  id VARCHAR(64) PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  slug VARCHAR(128) UNIQUE,
  parent_id VARCHAR(64),
  embedding_id VARCHAR(128),
  created_at DATETIME
);

CREATE TABLE segment_topics (
  segment_id VARCHAR(64),
  topic_id VARCHAR(64),
  score FLOAT,
  PRIMARY KEY(segment_id, topic_id)
);

CREATE TABLE claims (
  id VARCHAR(64) PRIMARY KEY,
  segment_id VARCHAR(64) NOT NULL,
  topic_id VARCHAR(64),
  stance ENUM('SUPPORT','OPPOSE','NEUTRAL','MIXED'),
  claim_text TEXT,
  evidence_text TEXT,
  confidence FLOAT,
  created_at DATETIME
);

CREATE TABLE processing_jobs (
  id VARCHAR(64) PRIMARY KEY,
  episode_id VARCHAR(64),
  job_type ENUM('COLLECT','DOWNLOAD','TRANSCRIBE','ANALYZE','INDEX'),
  status ENUM('PENDING','RUNNING','SUCCESS','FAILED','RETRYING'),
  retry_count INT DEFAULT 0,
  error TEXT,
  started_at DATETIME,
  finished_at DATETIME
);

CREATE TABLE users (
  id VARCHAR(64) PRIMARY KEY,
  username VARCHAR(64) UNIQUE,
  email VARCHAR(128) UNIQUE,
  password_hash VARCHAR(255),
  created_at DATETIME
);

CREATE TABLE user_interests (
  user_id VARCHAR(64),
  topic_id VARCHAR(64),
  weight FLOAT DEFAULT 1.0,
  PRIMARY KEY(user_id, topic_id)
);

CREATE TABLE listen_events (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id VARCHAR(64),
  episode_id VARCHAR(64),
  segment_id VARCHAR(64),
  event_type ENUM('PLAY','PAUSE','SEEK','COMPLETE','COLLECT','LIKE'),
  position_ms INT,
  created_at DATETIME,
  INDEX idx_user_time(user_id, created_at)
);
```

## 2.2 Elasticsearch segment 索引

```json
{
  "mappings": {
    "properties": {
      "segment_id": { "type": "keyword" },
      "episode_id": { "type": "keyword" },
      "podcast_id": { "type": "keyword" },
      "text": {
        "type": "text",
        "analyzer": "ik_max_word",
        "search_analyzer": "ik_smart"
      },
      "text_vector": {
        "type": "dense_vector",
        "dims": 1024,
        "index": true,
        "similarity": "cosine"
      },
      "start_ms": { "type": "integer" },
      "end_ms": { "type": "integer" },
      "topics": { "type": "keyword" },
      "published_at": { "type": "date" },
      "duration_ms": { "type": "integer" },
      "audio_url": { "type": "keyword", "index": false },
      "episode_title": { "type": "text", "fields": { "keyword": { "type": "keyword" } } },
      "podcast_title": { "type": "text", "fields": { "keyword": { "type": "keyword" } } }
    }
  }
}
```

---

# 3. Kafka 事件契约

统一事件包：

```json
{
  "event_id": "uuid",
  "event_type": "EpisodeDiscovered",
  "version": 1,
  "occurred_at": "2026-10-16T10:00:00Z",
  "payload": {}
}
```

Topic：

| Topic                         | 生产者      | 消费者         | 作用         |
| ----------------------------- | ----------- | -------------- | ------------ |
| `podcast.episode.discovered`  | Collector   | Transcriber    | 发现新单集   |
| `podcast.episode.downloaded`  | Transcriber | Analyzer       | 音频已下载   |
| `podcast.episode.transcribed` | Transcriber | Analyzer/Spark | 转写完成     |
| `podcast.segment.analyzed`    | Analyzer    | Indexer        | 片段分析完成 |
| `podcast.index.updated`       | Indexer     | API/看板       | 索引更新     |
| `podcast.job.failed`          | 所有 Worker | 管理后台       | 失败重试     |
| `podcast.user.event`          | API         | Spark/推荐     | 用户行为     |

EpisodeDiscovered：

```json
{
  "event_id": "evt_001",
  "event_type": "EpisodeDiscovered",
  "payload": {
    "episode_id": "ep102",
    "podcast_id": "pod001",
    "guid": "rss-guid-102",
    "title": "AI Agent 与未来职业",
    "audio_url": "https://example.com/audio.mp3",
    "published_at": "2026-10-01T08:00:00Z",
    "duration_sec": 3600
  }
}
```

---

# 4. 后端 REST API 契约

统一前缀：`/api/v1`

## 4.1 搜索

```http
GET /api/v1/search?q=AI会替代程序员吗&mode=hybrid&top_k=20
```

请求参数：

| 参数              | 类型                    | 说明        |
| ----------------- | ----------------------- | ----------- |
| q                 | string                  | 查询        |
| mode              | keyword/semantic/hybrid | 默认 hybrid |
| top_k             | int                     | 默认 20     |
| topics            | string[]                | 主题过滤    |
| podcast_id        | string                  | 播客过滤    |
| date_from/date_to | date                    | 时间过滤    |
| page              | int                     | 分页        |

响应：

```json
{
  "query": "AI会替代程序员吗",
  "mode": "hybrid",
  "took_ms": 42,
  "total": 2,
  "items": [
    {
      "segment_id": "ep36_seg27",
      "episode_id": "ep36",
      "podcast_id": "pod003",
      "episode_title": "技术与未来 第36期",
      "podcast_title": "技术与未来",
      "text": "未来程序员的价值不仅在于编写代码……",
      "highlight": "未来程序员的价值……",
      "start_ms": 1655200,
      "end_ms": 1712600,
      "audio_url": "https://example.com/audio.mp3",
      "jump_url": "/episode/ep36?t=1655.2",
      "topics": ["AI", "职业发展"],
      "scores": {
        "bm25": 12.3,
        "vector": 0.82,
        "rrf": 0.031
      },
      "reason": "语义匹配 · 27:35–29:12"
    }
  ]
}
```

## 4.2 推荐

```http
GET /api/v1/recommendations/home?user_id=u001
```

响应：

```json
{
  "sections": [
    {
      "type": "CONTINUE_LISTENING",
      "title": "继续收听",
      "items": []
    },
    {
      "type": "RECOMMENDED_EPISODES",
      "title": "为你推荐节目",
      "items": [
        {
          "episode_id": "ep102",
          "title": "AI Agent 的未来",
          "reason": "与最近收藏的「大模型应用」主题高度相关",
          "score": 0.91
        }
      ]
    },
    {
      "type": "RECOMMENDED_SEGMENTS",
      "title": "精彩片段",
      "items": []
    }
  ]
}
```

## 4.3 知识探索

```http
GET /api/v1/topics/{topic_id}/graph?depth=2
GET /api/v1/topics/{topic_id}/trend?range=month
GET /api/v1/topics/{topic_id}/opinions
```

观点响应：

```json
{
  "topic_id": "ai_jobs",
  "topic_name": "AI 对就业的影响",
  "insufficient_evidence": false,
  "stances": [
    {
      "stance": "SUPPORT",
      "summary": "AI 会创造新岗位",
      "claims": [
        {
          "claim_id": "c001",
          "claim_text": "AI 会创造新的职业类型",
          "evidence_text": "原文……",
          "segment_id": "ep36_seg27",
          "episode_title": "技术与未来 第36期",
          "start_ms": 1655200,
          "end_ms": 1712600,
          "source_url": "/episode/ep36?t=1655.2"
        }
      ]
    }
  ]
}
```

## 4.4 播放清单

```http
POST /api/v1/playlists/generate
```

请求：

```json
{
  "goal": "我想花 30 分钟了解大模型推理技术",
  "duration_min": 30,
  "preferences": ["技术", "大模型"]
}
```

响应：

```json
{
  "playlist_id": "pl001",
  "title": "30 分钟了解大模型推理",
  "total_duration_min": 28,
  "items": [
    {
      "order": 1,
      "segment_id": "ep12_seg08",
      "episode_title": "推理技术入门",
      "start_ms": 320000,
      "end_ms": 580000,
      "summary": "介绍推理的基本概念",
      "reason": "适合作为入门"
    }
  ]
}
```

## 4.5 智能问答

```http
POST /api/v1/qa/ask
```

请求：

```json
{
  "question": "跨播客看，AI 会替代程序员吗？",
  "top_k": 8
}
```

响应：

```json
{
  "answer": "不同播客中有两类观点……",
  "confidence": 0.78,
  "insufficient_evidence": false,
  "citations": [
    {
      "segment_id": "ep36_seg27",
      "episode_title": "技术与未来 第36期",
      "start_ms": 1655200,
      "end_ms": 1712600,
      "jump_url": "/episode/ep36?t=1655.2"
    }
  ]
}
```

## 4.6 管理后台

```http
GET /api/v1/admin/stats
GET /api/v1/admin/jobs?status=TRANSCRIBING&page=1
POST /api/v1/admin/jobs/{job_id}/retry
GET /api/v1/admin/experiments/search?query=...&modes=bm25,vector,hybrid
```

`/admin/stats` 响应：

```json
{
  "podcasts": 20,
  "episodes": 300,
  "segments": 27000,
  "audio_hours": 225,
  "indexed_segments": 26800,
  "processing_jobs": {
    "PENDING": 5,
    "RUNNING": 2,
    "SUCCESS": 293,
    "FAILED": 0
  },
  "search_latency_p95_ms": 85,
  "index_freshness_seconds": 1800
}
```

---

# 5. 内部服务接口定义

用 Python `Protocol` 固定契约，AI 生成时直接按接口实现。

```python
from typing import Protocol, List, Optional
from pydantic import BaseModel

class EmbeddingProvider(Protocol):
    async def encode(self, texts: list[str], batch_size: int = 64) -> list[list[float]]:
        ...

class LLMProvider(Protocol):
    async def summarize(self, text: str) -> str:
        ...
    async def extract_topics(self, text: str) -> list[str]:
        ...
    async def extract_claims(self, text: str, topic: str) -> list[dict]:
        ...
    async def answer_with_citations(self, question: str, contexts: list[dict]) -> dict:
        ...

class CollectorService(Protocol):
    async def discover_new_episodes(self) -> list[dict]:
        ...
    async def emit_discovered(self, episodes: list[dict]) -> None:
        ...

class TranscriberService(Protocol):
    async def transcribe(self, audio_url: str, language: str = "zh") -> dict:
        ...
    async def segment_transcript(self, transcript: dict) -> list[dict]:
        ...

class SearchService(Protocol):
    async def search(
        self,
        query: str,
        mode: str = "hybrid",
        top_k: int = 20,
        filters: Optional[dict] = None
    ) -> dict:
        ...

class RecommendationService(Protocol):
    async def recommend_for_user(self, user_id: str, context: dict) -> list[dict]:
        ...

class OpinionService(Protocol):
    async def compare_opinions(self, topic_id: str) -> dict:
        ...

class GraphService(Protocol):
    async def build_topic_graph(self, topic_id: str, depth: int = 2) -> dict:
        ...
```

---

# 6. 核心算法实现定义

## 6.1 混合检索

```python
async def hybrid_search(query: str, top_k: int = 20):
    # 1. 关键词检索
    bm25_hits = es.search(
        index="segment_index",
        query={"multi_match": {"query": query, "fields": ["text", "episode_title", "podcast_title"]}},
        size=top_k * 2
    )

    # 2. 向量检索
    query_vector = await embedding.encode([query])[0]
    knn_hits = es.search(
        index="segment_index",
        knn={"field": "text_vector", "query_vector": query_vector, "k": top_k * 2, "num_candidates": 200}
    )

    # 3. RRF 融合
    rrf = {}
    for rank, hit in enumerate(bm25_hits):
        rrf[hit.id] = rrf.get(hit.id, 0) + 1 / (60 + rank + 1)
    for rank, hit in enumerate(knn_hits):
        rrf[hit.id] = rrf.get(hit.id, 0) + 1 / (60 + rank + 1)

    return sorted(rrf.items(), key=lambda x: x[1], reverse=True)[:top_k]
```

## 6.2 转写与分段

```python
def segment_transcript(words: list[dict], min_ms=20000, max_ms=60000, overlap_ms=2000):
    segments = []
    current = []
    for word in words:
        current.append(word)
        duration = current[-1]["end_ms"] - current[0]["start_ms"]
        if duration >= min_ms and word["text"].endswith(("。", "！", "？", ".", "!", "?")):
            segments.append(current)
            current = current[-3:]  # 适度重叠
    if current:
        segments.append(current)
    return [
        {
            "start_ms": s[0]["start_ms"],
            "end_ms": s[-1]["end_ms"],
            "text": "".join([w["text"] for w in s])
        }
        for s in segments
    ]
```

## 6.3 推荐

冷启动：

```python
score = cosine_sim(user_interest_vector, segment_topic_vector)
```

有行为后：

```python
score = 0.5 * content_sim + 0.3 * user_topic_weight + 0.2 * quality_score
```

多样性：

```python
mmr = lambda rel, sim: 0.7 * rel - 0.3 * sim
```

推荐理由必须返回：

```json
{
  "reason": "与你最近收藏的「大模型应用」主题高度相关"
}
```

## 6.4 观点抽取

```python
def extract_claims(text: str, topic: str):
    prompt = f"""
    从以下播客片段中抽取与「{topic}」相关的明确观点。
    只返回有原文证据的观点，不要编造。
    返回 JSON：
    [{{"claim_text":"", "evidence_text":"", "stance":"SUPPORT|OPPOSE|NEUTRAL|MIXED", "confidence":0.0}}]
    文本：{text}
    """
    return llm.invoke(prompt)
```

没有足够证据时返回：

```json
{
  "insufficient_evidence": true,
  "message": "未发现足够相关观点"
}
```

---

# 7. Spark 任务接口

所有 Spark 任务统一 CLI：

```bash
spark-submit jobs/spark/clean_transcripts.py \
  --input hdfs:///podcastark/raw/segments/dt=2026-10-16 \
  --output hdfs:///podcastark/processed/segments_clean/dt=2026-10-16 \
  --run-id run_001
```

任务列表：

| 任务                         | 输入                   | 输出           | 作用             |
| ---------------------------- | ---------------------- | -------------- | ---------------- |
| `clean_transcripts.py`       | 原始 segment           | 清洗后 segment | 去重、去噪、分词 |
| `topic_clustering.py`        | embedding + text       | 聚类标签       | KMeans 主题聚类  |
| `trend_analysis.py`          | segment + topic + date | 主题趋势       | 按月统计         |
| `recommendation_features.py` | listen_events          | 用户兴趣权重   | 推荐特征         |
| `index_builder.py`           | 分析结果               | ES 批量写入    | 索引构建         |

输出 Parquet schema：

```text
segment_id: string
episode_id: string
podcast_id: string
start_ms: int
end_ms: int
text: string
topics: array<string>
embedding: array<float>
published_at: timestamp
```

---

# 8. 前端页面与接口映射

参考你给的图：

| 页面            | 路由               | 主要接口                                                     | 组件                                                |
| --------------- | ------------------ | ------------------------------------------------------------ | --------------------------------------------------- |
| 首页 · 智能发现 | `/home`            | `/recommendations/home`                                      | `RecommendationSection`, `PodcastCard`, `PlayerBar` |
| 搜索页          | `/search`          | `/search`                                                    | `SearchBar`, `SegmentCard`, `TranscriptViewer`      |
| 单集详情        | `/episode/:id`     | `/episodes/:id`, `/episodes/:id/transcript`                  | `Waveform`, `TranscriptSync`                        |
| 知识探索        | `/explore`         | `/topics/:id/graph`, `/topics/:id/trend`, `/topics/:id/opinions` | `KnowledgeGraph`, `TrendChart`, `OpinionCompare`    |
| 播放清单        | `/playlist/:id`    | `/playlists/generate`                                        | `PlaylistTimeline`                                  |
| 数据中心        | `/admin/dashboard` | `/admin/stats`, `/admin/jobs`                                | `JobStatusBoard`, `MetricChart`                     |

前端 TypeScript 类型：

```ts
export type SearchHit = {
  segment_id: string;
  episode_id: string;
  podcast_id: string;
  episode_title: string;
  podcast_title: string;
  text: string;
  highlight: string;
  start_ms: number;
  end_ms: number;
  audio_url: string;
  jump_url: string;
  topics: string[];
  scores: {
    bm25?: number;
    vector?: number;
    rrf?: number;
  };
  reason: string;
};

export type GraphData = {
  nodes: Array<{
    id: string;
    label: string;
    type: 'TOPIC' | 'PODCAST' | 'EPISODE' | 'SEGMENT' | 'CLAIM';
    score?: number;
  }>;
  edges: Array<{
    source: string;
    target: string;
    type: 'MENTIONS' | 'RELATED_TO' | 'SUPPORTS' | 'OPPOSES' | 'FROM_EPISODE';
    weight?: number;
  }>;
};
```

播放器跳转核心逻辑：

```ts
function jumpToSegment(hit: SearchHit) {
  player.seekTo(hit.start_ms / 1000);
  player.play();
  transcript.highlight(hit.segment_id);
}
```

---

# 9. 状态机与任务看板

每个 Episode 状态：

```text
DISCOVERED → QUEUED → DOWNLOADING → TRANSCRIBING → TRANSCRIBED → ANALYZING → INDEXED
                                                                          ↘ FAILED → RETRYING
```

管理后台展示：

- 已采集节目数
- 已转写音频时长
- 索引片段数
- 正在处理任务
- 处理吞吐量
- 搜索 P95 延迟
- 索引新鲜度：从发现新节目到可搜索的秒数

---

# 10. 环境变量与部署

`.env`：

```bash
DATABASE_URL=mysql+pymysql://user:pass@mysql:3306/podcastark
ES_URL=http://elasticsearch:9200
KAFKA_BOOTSTRAP=kafka:9092
REDIS_URL=redis://redis:6379/0
MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=minio
MINIO_SECRET_KEY=minio123
WHISPER_MODEL=large-v3
EMBEDDING_MODEL=BAAI/bge-m3
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxx
JWT_SECRET=change_me
```

`docker-compose.yml` 服务：

```text
web, api, collector, transcriber, analyzer, indexer,
mysql, elasticsearch, kafka, zookeeper, redis, minio,
spark-master, spark-worker
```

---

# 11. Vibe coding 启动顺序

建议按垂直切片做，不要先做所有基础设施。

1. **第 1 步：契约层**
   - 生成 `openapi.yaml`
   - 生成 `events/*.json`
   - 生成 `models.py` 和 `types.ts`

2. **第 2 步：Mock API**
   - FastAPI 返回假搜索、假推荐、假图谱
   - Vue3 页面全部接通 Mock

3. **第 3 步：真实数据最小闭环**
   - 采集 10 集 RSS
   - Whisper 转写 1 集
   - 写入 MySQL + ES
   - 搜索页可跳转播放

4. **第 4 步：核心功能**
   - 混合检索
   - 推荐
   - 转写同步高亮
   - 管理看板

5. **第 5 步：创新功能**
   - 观点碰撞
   - 主题演化
   - 自动播放清单
   - 有来源问答

6. **第 6 步：实验**
   - BM25 vs 向量 vs 混合
   - 单机 vs Spark
   - 完整重建 vs 增量更新
