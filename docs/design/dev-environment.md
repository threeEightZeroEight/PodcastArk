# macOS 本地开发环境准备规范（Dev Environment）

> 工程规范文档。**不属于接口契约**，不定义 API/事件模型。
> 目的：记录 PodcastArk（macOS Apple Silicon）本地开发环境的工具选型、**已执行的安装**、待验证项，以及 shell 配置（fnm zsh 集成）的最小改动与回退规范。
> 对应决策：D-06（Python 3.12 + uv；Node 当前受支持 LTS + fnm；pnpm）。
> 相关文档：`docs/design/secrets-and-config.md`（凭据与配置规范）。

## 1. 目标与原则

- **保留**本机既有运行时，不卸载、不覆盖：Python 3.13（conda base）、Node.js 26、Java 25。
- **不用 Homebrew 安装 python/node**（避免与 conda / 版本管理器冲突）：Python 走 `uv`，Node 走 `fnm`。
- Python 项目一律用 `uv venv` **隔离**，不在 conda base 安装项目依赖。
- 依赖按开发阶段渐进引入，避免过早安装重依赖。
- 所有涉及系统/用户环境的变更（Homebrew 安装、修改 `~/.zshrc`）**由用户手动执行**。

## 2. 工具选型规范（D-06）

| 领域 | 选型 | 说明 |
| --- | --- | --- |
| Python 运行时 | **Python 3.12**（`uv` 托管） | 与既有 conda 3.13 并存，不覆盖 |
| Python 依赖/虚拟环境 | **uv** | `uv python install` / `uv venv` / `uv` 锁文件 |
| Node.js | **当前受支持的 LTS**（`fnm` 管理，**不固定主版本**） | 主版本以实际安装结果为准；不再固定 Node 20 |
| Node 包管理 | **pnpm** | 经 `corepack enable pnpm` 或 `npm i -g pnpm` |
| 中间件 | **Docker**（不装本机） | MySQL/Elasticsearch/Kafka/Redis/MinIO 走容器 |

## 3. 用户已执行的安装记录

> 以下步骤均由**用户手动执行**（2026-10-25），**AI 未参与执行**，本仓库不代为安装。

| 工具 | 实际版本 | 备注 |
| --- | --- | --- |
| uv | **0.13.5** | Python 版本与依赖管理 |
| Python | **3.12.15** | 经 uv 管理 |
| fnm | **1.39.0** | Node 版本管理器 |
| Node.js | **24.22.1** | 经 fnm 安装（即当前 LTS 的实际拉取结果） |
| pnpm | **12.15.0** | |

**shell 配置**：`~/.zshrc` 已加入 `eval "$(fnm env --use-on-cd)"`（**修改前已备份**）。

## 4. 待验证项（尚未完成验证）

| # | 待验证 | 验证命令 | 期望 |
| --- | --- | --- | --- |
| 1 | Node 命令解析 | 重载新 shell 后执行 `node --version` | 解析到 fnm 管理的 `24.22.1`（需确认与既有 Node 26 的解析关系） |
| 2 | Python 解析 | `uv run python -V` | `Python 3.12.15` |
| 3 | pnpm 可用性 | `pnpm --version` | 正常输出版本 |

> 上述验证**尚未执行**；在完成前，不视为环境已最终就绪。

## 5. D-06 修订记录

- **原定**：Node.js 使用 Node 20 LTS。
- **修订（2026-10-25，用户确认）**：Node.js 改用**当前仍受支持的 LTS**，通过 `fnm` 管理，**不固定主版本**；已安装实际版本为 `24.22.1`。
- **正式登记**：待 `docs/design/decision-log.md` 建立（OP-A）时，将本修订正式登记入决策日志。

## 6. fnm zsh 集成规范（最小改动）

若（再次）修改 `~/.zshrc` 以启用/调整 fnm 集成，必须按序：

1. **先检查现有配置**，避免重复添加同一行（如已存在 `eval "$(fnm env --use-on-cd)"` 则跳过）。
2. **修改前备份**：`cp ~/.zshrc ~/.zshrc.bak-<日期>`。
3. **只做最小改动**：仅在合适位置追加必要一行 `eval "$(fnm env --use-on-cd)"`；不改动或删除其他行。
4. 重载 shell 生效（`source ~/.zshrc` 或新开终端）。

**回退**：删除追加的该行，或 `cp ~/.zshrc.bak-<日期> ~/.zshrc` 恢复备份。

> 注：本仓库不代为修改 `~/.zshrc`；以上由用户手动执行。

## 7. 分期准备

| 阶段 | 工具 | 状态 |
| --- | --- | --- |
| 现在（基础工具） | Homebrew、Xcode CLT、uv、Python 3.12、fnm、Node LTS、pnpm | **已就绪**（见 §3；§4 待验证） |
| S1（基础设施前） | Docker Desktop | 未装（中间件走容器） |
| Spark 阶段 / D-06 实测 | Java 17/21（`brew install temurin@17` 等，独立管理） | 未装（**不动系统 Java 25**） |
| 转写阶段 | FFmpeg（faster-whisper 经 PyAV 内置解码，按需） | 未装 |
| Spark/分析阶段 | `pyspark` / `torch` / `faster-whisper` 等 Python 包 | 未装（届时经 `uv` 加入项目依赖） |
| 各运行时 | Kafka / Elasticsearch / MySQL / Redis / MinIO | 不装本机，走 Docker |

## 8. 重要限定

- **本机工具已安装，不代表 PodcastArk 的项目依赖、项目虚拟环境、锁文件或兼容性测试已完成。**
- 项目依赖文件（如 `pyproject.toml`/`uv.lock`、`package.json`/`pnpm-lock.yaml`）、项目虚拟环境、以及 PySpark/Whisper/Java 等**兼容性实测**仍属 **D-06 落地（OP-C）** 范围，**尚未进行**。
- §4 的待验证项未完成前，不得声称环境已最终就绪。

## 9. 回退与风险

- **仓库**：本规范为文档，回退即删除本文件（已提交则用一次新提交 revert，不改历史）。
- **用户环境**：`~/.zshrc` 集成回退见 §6；工具卸载由用户自行决定，不在本仓库范围。
- **风险**：工具版本随上游更新而变化，本文档记录的版本为 2026-10-25 快照；后续变更应以实际 `--version` 为准。