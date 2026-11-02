#!/usr/bin/env bash
# 导出交接数据（只读，不影响正在运行的服务）。
#
# 用途：把「已落库」的业务数据 +「检索索引」导出，交给只做前端的同学。
#   - MySQL 业务数据  → <OUT>/podcastark.sql
#   - ES 检索索引     → <OUT>/segment_index.json、<OUT>/episode_index.json（elasticdump）
#
# 用法：bash scripts/export_handover_data.sh [导出目录，默认 data/export]
# 前置：本机 Docker 容器 podcastark-dev-mysql / ES 在 http://localhost:9200；node/npx 可用（elasticdump）。
set -euo pipefail

OUT="${1:-data/export}"
mkdir -p "$OUT"
echo "==> 导出目录：$OUT"

echo "==> [1/3] MySQL dump"
docker exec podcastark-dev-mysql \
  mysqldump -upodcastark -ppodcastark --single-transaction --default-character-set=utf8mb4 \
  podcastark > "$OUT/podcastark.sql"
echo "    OK -> $OUT/podcastark.sql ($(wc -c < "$OUT/podcastark.sql") bytes)"

echo "==> [2/3] ES segment_index"
npx --yes elasticdump \
  --input=http://localhost:9200/segment_index \
  --output="$OUT/segment_index.json" --type=data
echo "    OK -> $OUT/segment_index.json"

echo "==> [3/3] ES episode_index"
npx --yes elasticdump \
  --input=http://localhost:9200/episode_index \
  --output="$OUT/episode_index.json" --type=data
echo "    OK -> $OUT/episode_index.json"

echo "==> 完成。交接物：$OUT/podcastark.sql + $OUT/*.json；导入步骤见 docs/HANDOVER.md"