#!/usr/bin/env bash
# 导出交接数据（只读，不影响正在运行的服务）。
#
# 交付物（默认 data/export/）：
#   - podcastark.sql                    MySQL 全量业务数据
#   - segment_index.json                ES segment_index 数据（373,037 行）
#   - episode_index.json                ES episode_index 数据（366 行）
#   - episode_index_v1.mapping.json     下游建索引用 mapping
#   - segment_index_v1.mapping.json     下游建索引用 mapping
#   - SHA256SUMS.txt                    传输校验
#
# 用法：bash scripts/export_handover_data.sh [导出目录，默认 data/export]
# 前置：Docker 容器 podcastark-dev-mysql / ES 在 http://localhost:9200；npx 可用（elasticdump）。
set -euo pipefail

# elasticdump/curl 访问本地 ES 时不能被系统代理转发（否则 502）。
export NO_PROXY="localhost,127.0.0.1,::1"
export no_proxy="$NO_PROXY"

OUT="${1:-data/export}"
mkdir -p "$OUT"
STAMP="$(date +%Y%m%d%H%M%S)"
echo "==> 导出目录：$OUT"

echo "==> [1/5] MySQL dump"
docker exec podcastark-dev-mysql \
  mysqldump -upodcastark -ppodcastark --single-transaction --no-tablespaces \
  --default-character-set=utf8mb4 podcastark > "$OUT/podcastark.sql"
echo "    OK -> $OUT/podcastark.sql ($(wc -c < "$OUT/podcastark.sql") bytes)"

echo "==> [2/5] ES segment_index data"
npx --yes elasticdump \
  --input=http://localhost:9200/segment_index \
  --output="$OUT/segment_index.$STAMP.json" --type=data
mv -f "$OUT/segment_index.$STAMP.json" "$OUT/segment_index.json"
echo "    OK -> $OUT/segment_index.json ($(wc -l < "$OUT/segment_index.json") lines)"

echo "==> [3/5] ES episode_index data"
npx --yes elasticdump \
  --input=http://localhost:9200/episode_index \
  --output="$OUT/episode_index.$STAMP.json" --type=data
mv -f "$OUT/episode_index.$STAMP.json" "$OUT/episode_index.json"
echo "    OK -> $OUT/episode_index.json ($(wc -l < "$OUT/episode_index.json") lines)"

echo "==> [4/5] ES mappings"
curl -s --noproxy '*' http://localhost:9200/episode_index_v1/_mapping > "$OUT/episode_index_v1.mapping.json"
curl -s --noproxy '*' http://localhost:9200/segment_index_v1/_mapping > "$OUT/segment_index_v1.mapping.json"
echo "    OK -> mapping files"

echo "==> [5/5] SHA256"
# 使用相对文件名，保证解压到 podcastark-handover/ 后可直接 sha256sum -c。
( cd "$OUT" && sha256sum podcastark.sql segment_index.json episode_index.json \
  episode_index_v1.mapping.json segment_index_v1.mapping.json > SHA256SUMS.txt )
echo "    OK -> $OUT/SHA256SUMS.txt"

echo "==> 完成。交接物在 $OUT/；导入步骤见 docs/HANDOVER.md"
ls -lh "$OUT"