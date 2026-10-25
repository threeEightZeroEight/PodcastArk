# 凭据与配置规范（Secrets & Configuration）

> 工程规范文档。**不属于接口契约**，不定义 API/事件模型。
> 目的：约定本地凭据文件的保留方式、防止误提交的规则、环境变量命名，以及后续配置加载方案。

## 1. 背景与范围

- 本地存在凭据文件 `docs/podcastAPI`，内含 Podcast Index API 的 Key/Secret。
- 该文件**仅在本机工作区**，未提交、未推送。
- 处置原则：按正常安全配置规范处理——**排除出版本控制**，但不删除、不改名、不轮换、不视为已泄露事件。
- 本规范覆盖：凭据保留、防误提交、环境变量命名、配置加载方案（方案层）。

## 2. 本地凭据文件的保留方式

- 默认保留在 `docs/podcastAPI`（不改名、不删除），由 `.gitignore` 精确忽略。
- 也可自行迁移到已忽略的 `secrets/` 目录（如 `secrets/podcast_index.txt`），文件名自选。
- 无论放在何处，凭据内容**只在本机存在**，不进入仓库、不写入文档或日志。

## 3. 防误提交措施

`.gitignore` 已包含以下条目（精确 + 有限通用，低误伤）：

```text
docs/podcastAPI
secrets/
*.secret
```

提交前自检（只读命令）：

```bash
git status --short                    # 不应出现凭据文件
git check-ignore -v docs/podcastAPI   # 应命中忽略规则
```

注意事项：

- `.env` 已被忽略；`.env.example` **刻意保留**（仅占位，无真实值）。
- **不引入** `.env*` 之类宽泛规则，避免误伤 `.env.example`。
- 通用模式仅限 `secrets/` 与 `*.secret`，不扩大到可能误伤正常文件的通配符。

## 4. 环境变量命名

| 变量 | 说明 |
| --- | --- |
| `PODCAST_INDEX_API_KEY` | Podcast Index API Key |
| `PODCAST_INDEX_API_SECRET` | Podcast Index API Secret |
| `PODCAST_INDEX_API_BASE` | API 基址，默认 `https://api.podcastindex.org/api/1.0` |

`.env.example` 仅登记变量名与空值/占位，**不含任何真实凭据**。

## 5. 配置加载方案（待实现）

- **现状**：项目暂无统一配置加载模块；唯一的 env 读取点是 `services/api/alembic/env.py` 中的 `os.getenv("DATABASE_URL")`。
- **目标**：引入统一配置入口（如 `services/api/app/config.py`），从环境变量读取 `PODCAST_INDEX_API_KEY/SECRET/BASE` 等，供 Worker（collector）与 API 复用。
- **约束**：加载代码与依赖选型（如 `pydantic-settings` / `python-dotenv`）属于待确认决策 **D-06**；本文件**只记录方案，不实现代码、不安装依赖**。

## 6. 相关约束

- 不泄露密钥，不将真实密钥写入代码、日志或文档。
- 对音频执行下载/转写等处理前须核实授权（属数据采集阶段 E5，本规范不涉及）。