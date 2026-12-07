# PodcastArk · 播客方舟

**Turn long-form podcasts into searchable, locatable, replayable knowledge segments.**

PodcastArk is an open-source project for long-form audio discovery. Starting from public podcast RSS feeds, it handles audio download, speech recognition, segment modeling, semantic embeddings, and index construction, so that a user's question, the transcript, and the exact audio position all live on the same timeline.

[简体中文](README.md) · [English](README.en.md)

[![CI](https://github.com/threeEightZeroEight/PodcastArk/actions/workflows/ci.yml/badge.svg)](https://github.com/threeEightZeroEight/PodcastArk/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Node](https://img.shields.io/badge/node-20%2B-green)
![Elasticsearch](https://img.shields.io/badge/elasticsearch-8.13-yellow)
![License](https://img.shields.io/badge/license-MIT-green)

<p align="center">
  <img src="docs/generated/frontend-redesign/home-desktop.png" width="49%" alt="PodcastArk home page" />
  <img src="docs/generated/frontend-redesign/search-desktop.png" width="49%" alt="PodcastArk search page" />
</p>

---

## Why this project

Most podcast clients search by show title, description, or keyword, and return an entire episode. But the question users actually ask is usually:

> "Which episode talked about this, and at what minute?"

A user's wording rarely matches an episode title. Even after finding a relevant episode, they still have to scrub through the audio to locate the useful part. PodcastArk splits long audio into timestamped **segments**, builds both full-text and semantic indexes at the segment level, and returns the transcript, the source, and a playable time position directly.

## Core features

| Capability | Description |
| --- | --- |
| Semantic search | Keyword BM25, vector kNN, and hybrid RRF modes, returning highlighted text, time ranges, and jump links |
| Precise replay | Jump from a matched segment to the exact second in the audio, with synchronized transcript highlighting |
| Recommendations | Interest-tag cold start combined with recent searches and listening positions; every result carries a reason |
| Knowledge exploration | Global topic graph, topic trends, and cross-podcast opinion comparison with source tracing |
| Evidence-grounded opinions | Every opinion includes the original text and timestamp; when evidence is insufficient the API returns `insufficient_evidence` |
| Incremental pipeline | Incremental RSS collection, GUID deduplication, task state machine, retries, and event-driven indexing |
| Observability | Task status, processing latency, failure reasons, and search experiment records are queryable |

## Architecture

The project uses a **modular monolith plus standalone workers** rather than microservices. It is organized into three planes:

```mermaid
flowchart LR
  RSS[RSS / Atom] --> Collector[Collector]
  Collector -->|persist| MySQL[(MySQL)]
  Collector -->|task chain| Worker[Worker]
  Worker -->|lightweight events| Kafka[(Kafka)]
  Kafka --> Indexer[Indexer]
  Indexer --> ES[(Elasticsearch)]
  MySQL -->|JDBC| Spark[Spark MLlib]
  Spark -->|topic results| MySQL
  ES --> API[FastAPI]
  MySQL --> API
  API --> Web[Vue 3]
```

- **Online services**: FastAPI exposes search, recommendation, opinion, replay, and admin APIs; Vue 3 handles pages and playback state.
- **Asynchronous tasks**: Collector and Worker coordinate through the MySQL `processing_jobs` task chain. Kafka carries only lightweight events (identifiers, never transcripts or vectors).
- **Offline compute**: Spark clusters stored segments into global topics; results are published back to MySQL and turned into search documents by the Indexer.

MySQL stores business facts and task state, Elasticsearch handles retrieval, and audio is handed off through a unified storage key. The online API never performs transcription or clustering.

## Tech stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Collection | httpx, feedparser | RSS fetching, parsing, and field normalization |
| Storage | MySQL 8 + SQLAlchemy + Alembic | Business facts, task state, vectors, and topic relations |
| Messaging | Apache Kafka | Lightweight events and incremental indexing triggers |
| Search | Elasticsearch 8.13 + IK analyzer | BM25, kNN, and hybrid retrieval |
| Transcription | faster-whisper (CTranslate2, PyAV) | Local speech recognition with timestamped segments |
| Embeddings | BAAI/bge-m3 (1024-dim) | Shared semantic space for search, recommendations, and clustering |
| Offline compute | PySpark + MLlib KMeans | Global topic clustering and bulk writes |
| API | FastAPI + Uvicorn | REST API and health checks |
| Frontend | Vue 3 + Vite + TypeScript + Pinia | Pages, charts, and playback integration |
| Visualization | ECharts, Cytoscape, wavesurfer.js | Topic graph, trends, and audio replay |
| Orchestration | Docker Compose | Local middleware and Spark cluster |

## Quick start

### Prerequisites

- Python **3.12** and [uv](https://docs.astral.sh/uv/)
- Node.js **20+** (pnpm recommended)
- Docker and Docker Compose
- (Optional) Java 17/21 for running Spark jobs locally
- On Windows, run Docker and command-line scripts inside **WSL2**

### 1. Clone and install dependencies

```bash
git clone https://github.com/threeEightZeroEight/PodcastArk.git
cd PodcastArk
cp .env.example .env
uv sync --frozen
```

For real semantic embeddings (BGE-M3), install the optional dependency group:

```bash
uv sync --frozen --extra embedding
```

### 2. Start infrastructure

```bash
docker compose -f infra/docker-compose.yml up -d mysql elasticsearch zookeeper kafka
```

After startup:

- MySQL: `127.0.0.1:3306`
- Elasticsearch: `http://127.0.0.1:9200`
- Kafka: `127.0.0.1:9092`

> **Chinese search requires the IK analyzer.** The base Elasticsearch image does not include `analysis-ik`. Install a plugin version compatible with 8.13.0, or build your own image.

### 3. Configure environment variables

The project **does not load `.env` automatically**; configuration is read from process environment variables. Export them in the current shell:

```bash
set -a
source .env
set +a
```

When running on the host, point services at local ports (inside containers, use service names):

```bash
export DATABASE_URL="mysql+pymysql://podcastark:podcastark@127.0.0.1:3306/podcastark"
export ES_URL="http://127.0.0.1:9200"
export KAFKA_BOOTSTRAP="127.0.0.1:9092"
```

### 4. Initialize the database

```bash
cd services/api
uv run alembic upgrade head
cd ../..
```

### 5. Self-check and start the API

```bash
uv run python -m services.cli check
uv run python -m services.cli health

uv run uvicorn services.api.app.main:app --reload --port 8000
```

`http://127.0.0.1:8000/health` should return a healthy status.

### 6. Start the frontend

```bash
cd apps/web
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. `/api` is proxied to `http://127.0.0.1:8000` by Vite; override with `VITE_API_TARGET` if needed.

### 7. (Optional) Enable real transcription and the worker

Speech models are not loaded by default. To process real audio, enable transcription in `.env` or the current shell:

```bash
export TRANSCRIBE_ENABLED=true
export WHISPER_MODEL=small
export WHISPER_DEVICE=cpu
export WHISPER_COMPUTE_TYPE=int8

uv run python -m services.cli run
```

The first run downloads the model. The cache directory is controlled by `WHISPER_CACHE_DIR` (default `data/models`, ignored by `.gitignore`). Without a GPU, `small` + CPU + `int8` is recommended.

### Known issue: Kafka advertised listener

Compose sets `KAFKA_ADVERTISED_LISTENERS` to `PLAINTEXT://kafka:9092`, and the host usually cannot resolve the hostname `kafka`. If you run the worker or API on the host, add this to your hosts file:

```
127.0.0.1 kafka
```

On Linux, macOS, and WSL2, edit `/etc/hosts`; on Windows, edit `C:\Windows\System32\drivers\etc\hosts`. Alternatively, use a Compose override that advertises `PLAINTEXT://127.0.0.1:9092`.

## Configuration

See [`.env.example`](.env.example) for the full list. Common variables:

| Variable | Description |
| --- | --- |
| `DATABASE_URL` | MySQL connection string |
| `ES_URL` | Elasticsearch endpoint |
| `KAFKA_BOOTSTRAP` | Kafka broker address; event publishing is disabled when unset |
| `EMBEDDING_PROVIDER` | Empty means a rule-based bag-of-words vector (non-semantic); set to `bge-m3` for real embeddings |
| `EMBEDDING_DEVICE` | `auto` / `cuda` / `cpu` |
| `TRANSCRIBE_ENABLED` | Whether to register and initialize the real transcriber; defaults to `false` |
| `WHISPER_MODEL` | Whisper model size; defaults to `small` |
| `AUDIO_STORAGE_ROOT` | Audio storage root; defaults to `data/audio` |
| `COLLECTOR_FEEDS_FILE` | Feed source file, one `podcast_id\|rss_url` per line |
| `INDEX_ENABLED` | Whether to register the indexing processor; requires `ES_URL` |
| `ANALYZE_ENABLED` | Whether to register the analysis processor |

> `.env`, `docs/podcastAPI`, and `data/` are ignored by `.gitignore`. Never commit real secrets, audio, models, or data exports.

## Data and models

The current demonstration dataset contains:

- **10 podcasts / 367 episodes** (366 indexed)
- **373,037 segments**
- **44 global topics** across technology, health, film, and literature
- **1024-dimensional** float32 segment embeddings

Data comes from public podcast RSS / Atom feeds. Only sources explicitly allowed for processing are handled, and entries without an `audio_url` are skipped.

Models:

- **BAAI/bge-m3** (1024-dim multilingual semantic embeddings)
- **faster-whisper** (local speech recognition)

Audio, model caches, database exports, and index exports live under `data/` and are **not distributed with the repository**. Reproducing the full pipeline requires your own legally processable RSS feeds and audio.

## API overview

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `GET` | `/search` | Segment search with `keyword` / `semantic` / `hybrid` modes |
| `GET` | `/search/episodes` | Episode-level search |
| `GET` | `/episodes/{id}` | Episode metadata |
| `GET` | `/episodes/{id}/transcript` | Transcript and segments |
| `GET` | `/episodes/{id}/segments` | Segment list |
| `GET` | `/recommendations/home` | Home recommendations with reasons |
| `GET` | `/topics` | Topic list |
| `GET` | `/topics/{id}/graph` | Topic graph |
| `GET` | `/topics/{id}/trend` | Topic trend |
| `GET` | `/topics/{id}/opinions` | Cross-podcast opinion comparison |
| `POST` | `/qa/ask` | Evidence-grounded question answering |
| `GET` | `/admin/jobs` | Task status |
| `GET` | `/admin/stats` | Data and processing statistics |
| `POST` | `/admin/jobs/{id}/retry` | Retry a failed task |
| `POST` | `/feeds` | Register a new RSS source |

The full contract lives in [`packages/contracts/openapi.yaml`](packages/contracts/openapi.yaml). Without real semantic embeddings, `semantic` and `hybrid` explicitly return `501` instead of pretending rule-based vectors are semantic results.

## Project structure

```text
services/api/        FastAPI, ORM, and Alembic migrations
services/collector/  RSS collection, normalization, deduplication, scheduling
services/worker/     Runner, download, transcription, analysis, event and index processors
services/indexer/    Kafka consumption and incremental indexing
jobs/spark/          Topic clustering, index rebuild, and topic publication
apps/web/            Vue 3 frontend
packages/contracts/  OpenAPI, event contracts, and shared types
infra/               Docker Compose and middleware configuration
scripts/             Verification, evaluation, and operations scripts
docs/                Design docs, development guide, and experiment records
data/                Runtime data (audio, model caches) — not committed
```

## Current status and limitations

This is a runnable, verifiable end-to-end practice project, not a production platform. The boundaries are intentional:

- The repository **does not include** demo data, audio, or models; bring your own RSS sources and run the pipeline.
- Semantic search requires `EMBEDDING_PROVIDER=bge-m3` and real embeddings. Rule-based vectors must not be compared with BGE-M3 vectors.
- Transcription is disabled by default and downloads a model on first use; CPU transcription of long audio is slow.
- Chinese keyword search requires the IK analyzer plugin.
- The task queue is a single MySQL database with polling, suitable for small to medium workloads; higher throughput requires sharding or a dedicated queue.
- Admin endpoints do not provide production-grade authentication or multi-tenant isolation. Default credentials are for local development only.
- Some pages and knowledge-exploration features depend on real processed data; an empty database only shows empty states.
- Offline text cleaning and index rebuild scripts are still evolving and should not be treated as full production capabilities.

## Development and testing

```bash
# Offline tests (no network, no model downloads, no MySQL/Kafka)
uv sync --frozen
uv run pytest services scripts/tests -q

# Frontend type check and build
cd apps/web
npm ci
npm run build
```

CI is defined in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). On push and pull requests it runs backend offline tests, an offline Alembic DDL check, and the frontend build.

For environment setup, dependency services, database initialization, CLI usage, and troubleshooting, see [`docs/development.md`](docs/development.md). For data models, state machines, and implementation details, see [`docs/PodcastArk 具体实现文档.md`](docs/PodcastArk%20具体实现文档.md).

## Contributing

Issues and pull requests are welcome:

1. Open an issue describing the problem or improvement; discuss larger changes before coding.
2. Fork the repository and create a branch from `main`.
3. Follow [Conventional Commits](https://www.conventionalcommits.org/) (for example, `fix(worker): ...`, `feat(search): ...`).
4. Run backend tests and the frontend build before submitting. Never commit secrets, audio, models, or data exports.
5. Describe the motivation, impact, and verification steps in the pull request.

## License

This project is licensed under the [MIT License](LICENSE).

Copyright (c) 2026 PodcastArk contributors.

## Acknowledgements

PodcastArk builds on the following open-source projects and models:

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and CTranslate2
- [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3)
- [Apache Spark](https://spark.apache.org/) and [Apache Kafka](https://kafka.apache.org/)
- [Elasticsearch](https://www.elastic.co/elasticsearch/)
- [FastAPI](https://fastapi.tiangolo.com/), [Vue 3](https://vuejs.org/), and [Vite](https://vitejs.dev/)
- [wavesurfer.js](https://wavesurfer.xyz/), [ECharts](https://echarts.apache.org/), and [Cytoscape.js](https://js.cytoscape.org/)

Thanks to all public podcast creators for the content and RSS feeds that make this project possible.