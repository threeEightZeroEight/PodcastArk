# PodcastArk · 播客方舟

基于大数据与多模态智能分析的播客内容发现与语义检索平台。从"发现一档播客"升级到"发现播客中的知识"。

## 定位

- **核心问题**：内容发现难、信息定位难、知识获取慢、知识关联弱、内容持续增长。
- **三级数据**：`Podcast → Episode → Segment`，搜索索引面向 Segment，实现"时间感知音频检索"。
- **两大创新主线**：时间感知语义检索、跨播客观点碰撞与原文溯源。

## 架构

模块化单体 + 独立 Worker（不拆微服务）：

- `services/api`：FastAPI 模块化单体（唯一在线服务）。
- `services/collector` / `transcriber` / `analyzer` / `indexer`：数据管线的独立 Worker 进程，经 Kafka 事件 + 共享存储协作。
- `jobs/spark`：离线批处理（清洗/聚类/趋势/特征/全量重建索引）。

## 技术栈

- 后端：FastAPI + SQLAlchemy + Elasticsearch + Kafka + MySQL + Redis
- 前端：Vue3 + TypeScript + Pinia + ECharts + Cytoscape + wavesurfer.js
- 转写：faster-whisper + FFmpeg
- 检索：ES `keyword / semantic / hybrid`（hybrid = BM25 + kNN + RRF）
- Embedding：BGE-M3，1024 维

## 决策基线（§12，Phase 0 锁定）

| 决策 | 默认值 |
| --- | --- |
| 语言 | 中文（IK 分词） |
| Embedding | `BAAI/bge-m3`，1024 维 |
| LLM | OpenAI 兼容接口（DeepSeek/Qwen/Ollama） |
| Whisper/GPU | 无 GPU 用 `small`/`base`，先测速 |
| 规模 | 原型 10–20 集，第一版 100–300 集 |

## 目录结构

```
packages/contracts/   契约层（openapi.yaml / events/*.json / models.py / types.ts）
services/             api（单体）+ collector/transcriber/analyzer/indexer（Worker）
jobs/spark/           离线批处理
apps/web/             Vue3 前端
infra/                docker-compose + mysql/es/kafka 配置
docs/                 设计文档（design/）与生成文档（generated/）
```

## 快速开始

```bash
cp .env.example .env
docker compose -f infra/docker-compose.yml up -d
```

见 `docs/PodcastArk 具体实现文档.md` 获取完整实现计划、状态机、数据模型与分阶段路线。

## 约束（实现自查）

- 推荐结果必须带 `reason`；观点必须带原文证据 + 来源时间戳，证据不足返回 `insufficient_evidence=true`。
- 真实数据只来自转写，LLM 仅抽取/组织，不编造；Mock 用 `X-Mock` 头标识。
- 事件 payload 轻量化（向量/全文不入 Kafka）。