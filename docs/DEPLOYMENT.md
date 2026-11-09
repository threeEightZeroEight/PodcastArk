# PodcastArk 部署文档

> 本文件说明两种部署路径：
> **路径 A** = 完整开发栈（WSL2 + Docker：MySQL / ES / Kafka / Redis / api / worker / web）；
> **路径 B** = 前端交接人最小栈（只导入已导出数据 + 跑只读 api + 前端）。
> 相关文档：[`development.md`](development.md)（开发与故障排查）、[`HANDOVER.md`](HANDOVER.md)（交接清单）。

---

## 0. 快速选择

| 场景 | 使用路径 | 需要跑 worker 吗 |
| --- | --- | --- |
| 需要重新采集 / 下载 / 转写 / 聚类 / 重建索引 | 路径 A | ✅ |
| 只做前端改写，数据已由上一手导出 | 路径 B | ❌ |

本仓库当前交付状态：数据管线已跑完、索引 `READY`，交接人默认走**路径 B**，仅需导入
`data/export/` 下 SQL、两份 ES NDJSON、两份 mapping 与 SHA256 校验文件，并启动只读 api + `apps/web`。
也可直接交付 `podcastark-handover-20261109.tar.gz`（1.5 GB，内含全部文件）。

---

## 1. 路径 A：完整开发栈（WSL2 + Docker）

### 1.1 前置条件

| 组件 | 要求 |
| --- | --- |
| Windows | Windows 10/11 + WSL2 |
| WSL 发行版 | Ubuntu 24.04（或等同） |
| Docker | Docker Engine + Compose v2（在 WSL 内可用） |
| 内存 | 建议给 WSL 分配 **8 GB**（见 1.2） |
| 磁盘 | 至少 20 GB 可用（ES + MySQL + 模型 + 音频） |
| Python / Node | 仅本机 venv 跑法需要；纯容器跑法可跳过 |

### 1.2 WSL 资源配置（.wslconfig）

在 Windows 用户目录创建/修改 `%UserProfile%\.wslconfig`：

```ini
[wsl2]
memory=8GB
swap=6GB
networkingMode=mirrored
autoProxy=true

[experimental]
autoMemoryReclaim=gradual
```

> 若宿主使用 `127.0.0.1` 本地代理，必须用 `networkingMode=mirrored` + `autoProxy=true`，否则 WSL NAT 模式无法访问 Windows localhost 代理（表现为 `curl` 返回 000、音频下载 `Errno 113`）。

> 本项目曾因 WSL 自启多个高占用服务 + 分配 10 GB 内存，导致 Windows 内存 96% 反复断电。
> 若宿主机器也自动启动了 `rc-local.service` 等自启脚本，建议在 WSL 内执行：
> `sudo systemctl mask rc-local.service`。

### 1.3 获取代码与配置

```bash
git clone <repo> && cd PodcastArk
cp .env.example .env
```

编辑 `.env`，至少确认：

```dotenv
DATABASE_URL=mysql+pymysql://podcastark:podcastark@mysql:3306/podcastark
ES_URL=http://elasticsearch:9200
KAFKA_BOOTSTRAP=kafka:29092
```

可选（启用真实语义 / 问答）：

```dotenv
EMBEDDING_PROVIDER=bge-m3
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_DIM=1024
EMBEDDING_DEVICE=cpu
EMBEDDING_CACHE_DIR=data/models/embeddings
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1

LLM_PROVIDER=deepseek
LLM_MODEL=deepseek-chat
LLM_API_KEY=<your-key>

PODCAST_INDEX_API_KEY=<key>
PODCAST_INDEX_API_SECRET=<secret>
```

> `.env` 已被 `.gitignore` 忽略，**禁止提交**。

### 1.4 启动（必须使用 start_dev.sh）

```bash
# 在 WSL Ubuntu、仓库根目录执行
bash scripts/start_dev.sh build
bash scripts/start_dev.sh up -d
bash scripts/start_dev.sh ps
```

`scripts/start_dev.sh` 做两件事：① 从 `.env` 读取 `PODCAST_INDEX_API_KEY` /
`PODCAST_INDEX_API_SECRET` / `LLM_API_KEY` 并 `export` 到宿主环境；② 调用
`docker compose -f infra/docker-compose.dev.yml "$@"`。

> ⚠️ **不要**用 `docker compose --env-file .env`。Compose 会对 `.env` 值做变量插值，
> 密钥中的 `$` 会被当成变量吞掉（`PODCAST_INDEX_API_SECRET` 40→31 字符），发现接口返回 401。

### 1.5 服务与端口

| 服务 | 容器名 | 宿主端口 | 说明 |
| --- | --- | --- | --- |
| MySQL | `podcastark-dev-mysql` | **3307** | 规避 Windows 原生 MySQL 占用 3306 |
| Elasticsearch | `podcastark-dev-es` | **9200** | ES 9.5.1 + IK 9.5.1，单节点 |
| Kafka | `podcastark-dev-kafka` | **19092** | 3.9 KRaft 单节点 |
| Redis | `podcastark-dev-redis` | **6380** | |
| API | `podcastark-dev-api` | **8000** | FastAPI，只读为主 |
| Worker | `podcastark-dev-worker` | — | 下载 / 转写 / 分析 / 索引 |
| Web | `podcastark-dev-web` | **5173** | nginx 托管 `dist` + 反代 `/api` |

所有服务均配置 `restart: unless-stopped`，Docker 重启后自动拉起。

### 1.6 健康检查

```bash
curl http://127.0.0.1:9200/_cluster/health
curl http://127.0.0.1:8000/health
docker exec -it podcastark-dev-mysql mysql -upodcastark -ppodcastark podcastark -e "SELECT COUNT(*) FROM episodes;"
```

### 1.7 依赖 embedding 的容器注意事项

api / worker 镜像**未内置** torch / sentence-transformers（在线构建会拉入约 2.5 GB 的 CUDA torch，
极易超时）。当前容器通过挂载宿主 venv 的 `site-packages` 实现语义检索：

```yaml
volumes:
  - /home/acer/.venvs/podcastark/lib/python3.12/site-packages:/opt/hostsite:ro
  - ../data/models:/app/data/models:ro
environment:
  PYTHONPATH: /opt/hostsite
  HF_HUB_OFFLINE: "1"
  TRANSFORMERS_OFFLINE: "1"
```

换机器 / 换用户时，需同步修改该挂载路径，或自行构建含 CPU 版 torch 的镜像。若宿主没有该 venv，
语义检索会不可用（`/search?mode=semantic|hybrid` 返回 501），keyword 检索不受影响。

### 1.8 停止与清理

```bash
bash scripts/start_dev.sh down          # 停止容器，保留数据卷
bash scripts/start_dev.sh down -v       # ⚠️ 同时删除 MySQL / ES 数据卷
```

> 若曾用 `docker cp` 把代码塞进容器，`up --force-recreate` 后这些改动会丢失；
> 请通过重新构建镜像（`build`）或再次 `cp` 来同步代码。

---

## 2. 路径 B：交接人最小栈（只读）

### 2.1 拓扑

```
[ MySQL ] ← 导入 data/export/podcastark.sql
    ▲
[ ES ]    ← 按 mapping 建 episode_index_v1 / segment_index_v1 + elasticdump 导入
    ▲
[ API ]   ← services/api（uvicorn），连 MySQL + ES
    ▲ /api（Vite / nginx 代理）
[ apps/web ] ← 主要改这里
```

### 2.2 导入 MySQL

```bash
# 建库
mysql -h 127.0.0.1 -P 3306 -u <user> -p -e "CREATE DATABASE podcastark CHARACTER SET utf8mb4;"

# 导入（含表结构 + 数据）
mysql -h 127.0.0.1 -P 3306 -u <user> -p podcastark < data/export/podcastark.sql

# 容器方式
docker exec -i <mysql容器> mysql -u<user> -p<pass> podcastark < data/export/podcastark.sql
```

> dump 已含表结构与 `alembic_version = 0007_topic_domain`，导入后**无需** `alembic upgrade`。
> 当前 dump 约 **1.8 GB（1,932,484,726 bytes）**，含 366 集 / 373,037 段。

### 2.3 导入 Elasticsearch

前置：ES **9.5.1** 已安装 **IK 9.5.1** 插件。

```bash
# 1) 先按导出 mapping 建实体索引（不要手写 mapping）
#    data/export/episode_index_v1.mapping.json
#    data/export/segment_index_v1.mapping.json
#    若用 curl：PUT /episode_index_v1 与 PUT /segment_index_v1，body 为对应 mapping 文件。

# 2) elasticdump 灌数据
npx --yes elasticdump --input=./data/export/episode_index.json \
  --output=http://127.0.0.1:9200/episode_index_v1 --type=data
npx --yes elasticdump --input=./data/export/segment_index.json \
  --output=http://127.0.0.1:9200/segment_index_v1 --type=data

# 3) 建别名（查询端点写死走别名）
curl -X POST "http://127.0.0.1:9200/_aliases" -H 'Content-Type: application/json' -d '{
  "actions": [
    {"add": {"index": "episode_index_v1", "alias": "episode_index"}},
    {"add": {"index": "segment_index_v1", "alias": "segment_index"}}
  ]
}'

# 4) 校验
curl "http://127.0.0.1:9200/episode_index/_count"   # 期望 366
curl "http://127.0.0.1:9200/segment_index/_count"   # 期望 373037
```

> ⚠️ `episode_index` / `segment_index` 是**别名**，不是实体索引。若先建了同名实体索引，
> 再建别名会返回 400；需先删除实体索引或改用 `_v1` 命名。

### 2.4 启动 API

```bash
uv sync --frozen

# 以进程环境变量注入（项目不自动加载 .env）
export DATABASE_URL="mysql+pymysql://<user>:<pass>@127.0.0.1:3306/podcastark"
export ES_URL="http://127.0.0.1:9200"

uv run uvicorn services.api.app.main:app --host 0.0.0.0 --port 8000
```

> 需要 semantic / hybrid / 问答时，再配置 `EMBEDDING_PROVIDER=bge-m3` 等变量并确保模型缓存在
> `data/models/embeddings`。未配置时语义检索返回 **501**，keyword 仍可用。

### 2.5 启动前端

```bash
cd apps/web
npm install --registry=https://registry.npmmirror.com
npm run dev                 # http://localhost:5173，/api 代理到 :8000
# 后端不在本机默认端口时：
VITE_API_TARGET=http://<api-host>:8000 npm run dev
```

生产构建：

```bash
npm run build               # 类型检查 + 输出 dist/
```

或直接跑前端容器（nginx 反代 `api:8000`）：

```bash
docker build -t podcastark-web:dev apps/web
docker run -p 5173:80 podcastark-web:dev
```

> 前端容器内的 `proxy_pass http://api:8000/` 依赖 Docker 网络中存在名为 `api` 的服务；
> 单独 `docker run` 时请改用 Vite 代理或自行改写 `nginx.conf` 的后端地址。

### 2.6 验收

```bash
uv run python scripts/verify_e2e.py --api-url http://127.0.0.1:8000
# 期望输出：RESULT=ALL_PASS
```

---

## 3. 配置速查

| 变量 | 用途 | 备注 |
| --- | --- | --- |
| `DATABASE_URL` | MySQL 连接串 | 必须 `utf8mb4` |
| `ES_URL` | Elasticsearch 地址 | 缺失时检索相关端点 503 |
| `KAFKA_BOOTSTRAP` | 事件总线 | worker 未配置则不注册 `PUBLISH_EVENT` |
| `EMBEDDING_PROVIDER` | `bge-m3` 或留空 | 留空为规则式词袋向量（非语义） |
| `EMBEDDING_DEVICE` | `auto` / `cpu` / `cuda` | `auto` 优先 CUDA，失败回退 CPU |
| `EMBEDDING_CACHE_DIR` | BGE-M3 缓存目录 | 不入库 |
| `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` | 离线加载 | 模型已缓存时设为 1 |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` | 问答与观点摘要 | 无 key 时按规格降级 |
| `PODCAST_INDEX_API_KEY` / `_SECRET` | 发现接口 | 含 `$` 的密钥必须走 `start_dev.sh` |
| `INDEX_ENABLED` / `ANALYZE_ENABLED` / `TRANSCRIBE_ENABLED` | worker 能力开关 | 路径 B 全部无需开启 |

---

## 4. 故障排查

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 发现接口 401 | 密钥含 `$` 被 Compose 插值截断 | 用 `bash scripts/start_dev.sh ...` 重建 api |
| `/search` 返回 503 | ES 不可达 | 检查 `ES_URL`、ES 容器健康 |
| `/search?mode=semantic` 返回 501 | 未配置 embedding provider | 配置 `EMBEDDING_PROVIDER=bge-m3` |
| `unknown analyzer [ik_max_word]` | IK 插件缺失 | 安装 `analysis-ik 9.5.1` 并重启 ES |
| ES 集群 `yellow` | 单节点副本未分配 | `PUT /<index>/_settings {"index":{"number_of_replicas":0}}` |
| BGE-M3 加载失败 / 维度不符 | 模型缓存不完整或容器无 `/opt/hostsite` | 补齐 `data/models/embeddings`，修正 venv 挂载 |
| 容器重建后代码回退 | `docker cp` 的改动被覆盖 | 重新 `build` 镜像或重新 `cp` |
| `elasticdump` 返回 502 | 系统代理把 localhost:9200 也转发 | 先 `export NO_PROXY=localhost,127.0.0.1`（导出脚本已内置） |
| WSL 内 `curl` 返回 000 / 音频 `Errno 113` | WSL NAT 无法访问 Windows localhost 代理 | `.wslconfig` 设 `networkingMode=mirrored` + `autoProxy=true` 后 `wsl --shutdown` |
| 中文字段乱码 | 连接非 utf8mb4 | 确认库表与连接串均为 `utf8mb4` |

更完整的开发期排查见 [`development.md`](development.md) §7。