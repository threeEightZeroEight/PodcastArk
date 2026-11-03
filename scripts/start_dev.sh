#!/usr/bin/env bash
# 启动 dev compose，并安全注入 .env 中「含特殊字符($)」的密钥。
#
# 背景：compose 的 env_file 会对值做变量插值，密钥里的 `$xxx` 会被当变量吞掉
#        （如 PODCAST_INDEX_API_SECRET 被截断）→ 认证 401。
# 方案：把这几项从 .env 读出后 **export 到宿主环境**，再由 compose 的
#        `environment: ${...}` 注入（宿主变量值不再被二次插值），从而保持完整。
#
# 用法：bash scripts/start_dev.sh up -d --force-recreate --no-deps api
set -eu
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  while IFS= read -r line; do
    case "$line" in
      PODCAST_INDEX_API_KEY=*|PODCAST_INDEX_API_SECRET=*|LLM_API_KEY=*) export "$line" ;;
    esac
  done < .env
fi

exec docker compose -f infra/docker-compose.dev.yml "$@"