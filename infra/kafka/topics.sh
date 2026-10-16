#!/usr/bin/env bash
# PodcastArk Kafka topic 创建脚本（对齐实现文档 §4.4，6 条 topic）
set -euo pipefail

BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:9092}"
PARTITIONS="${PARTITIONS:-1}"
REPLICATION="${REPLICATION:-1}"

topics=(
  "podcast.episode.discovered"
  "podcast.episode.transcribed"
  "podcast.segment.analyzed"
  "podcast.index.updated"
  "podcast.job.failed"
  "podcast.user.event"
)

for t in "${topics[@]}"; do
  kafka-topics.sh --bootstrap-server "$BOOTSTRAP" \
    --create --if-not-exists \
    --topic "$t" \
    --partitions "$PARTITIONS" \
    --replication-factor "$REPLICATION"
  echo "topic ready: $t"
done