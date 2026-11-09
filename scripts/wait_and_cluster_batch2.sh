#!/usr/bin/env bash
# 等待第二批 49 集全部 INDEXED，然后按领域聚类、发布、重建 ES。
# 在 WSL Ubuntu 中运行；日志写入 data/logs/batch2_cluster.log。
set -u

REPO="/mnt/c/Users/Acer/codes/PodcastArk"
DB_URL="mysql+pymysql://podcastark:podcastark@127.0.0.1:3307/podcastark?charset=utf8mb4"
ES_URL="http://127.0.0.1:9200"
RUN_ID="auto-20261108"
VENV="/home/acer/.venvs/podcastark/bin/python"
LOG="$REPO/data/logs/batch2_cluster.log"
mkdir -p "$REPO/data/logs"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; echo "[$(date '+%F %T')] $*"; }

mysql_count() {
  wsl_mysql=""
  docker exec podcastark-dev-mysql mysql -N -B -upodcastark -ppodcastark podcastark -e "$1" 2>/dev/null || true
}

cd "$REPO" || exit 1
log "watcher started; waiting for batch2 episodes to finish"

while true; do
  indexed=$(docker exec podcastark-dev-mysql mysql -N -B -upodcastark -ppodcastark podcastark -e "SELECT COUNT(*) FROM episodes e JOIN podcasts p ON p.id=e.podcast_id WHERE p.category IN ('health','film','literature') AND e.status='INDEXED';" 2>/dev/null | tr -d '\r')
  failed=$(docker exec podcastark-dev-mysql mysql -N -B -upodcastark -ppodcastark podcastark -e "SELECT COUNT(*) FROM episodes e JOIN podcasts p ON p.id=e.podcast_id WHERE p.category IN ('health','film','literature') AND e.status='FAILED';" 2>/dev/null | tr -d '\r')
  indexed=${indexed:-0}
  failed=${failed:-0}
  log "indexed=$indexed/49 failed=$failed"
  if [ "$failed" -gt 0 ]; then
    log "retrying failed episodes via api container"
    docker exec podcastark-dev-api python scripts/retry_failed_episodes.py --all-batch2 >> "$LOG" 2>&1 || true
    sleep 30
    continue
  fi
  if [ "$indexed" -ge 49 ]; then
    break
  fi
  sleep 120
done

log "all 49 indexed; stopping worker/ES/Kafka/Redis to free memory for Spark"
restore_services() {
  docker start podcastark-dev-kafka podcastark-dev-redis podcastark-dev-es podcastark-dev-worker >> "$LOG" 2>&1 || true
}
trap restore_services EXIT
docker stop podcastark-dev-worker podcastark-dev-es podcastark-dev-kafka podcastark-dev-redis >> "$LOG" 2>&1 || true

export PYSPARK_SUBMIT_ARGS="--driver-memory 6g --jars /home/acer/mysql-connector-j.jar pyspark-shell"
export PYSPARK_PYTHON="/home/acer/.venvs/podcastark/bin/python"
export PYSPARK_DRIVER_PYTHON="/home/acer/.venvs/podcastark/bin/python"
export SPARK_LOCAL_IP="127.0.0.1"
export DATABASE_URL="$DB_URL"
export ES_URL="$ES_URL"

run_cluster() {
  domain="$1"; k="$2"; output="$3"
  log "clustering domain=$domain k=$k"
  "$VENV" -c "import sys; from jobs.spark.topic_clustering import main; raise SystemExit(main(sys.argv[1:]))" \
    --input "$DB_URL" --output "$output" --run-id "$RUN_ID" --k "$k" --domain "$domain" --append >> "$LOG" 2>&1
  rc=$?
  log "cluster domain=$domain rc=$rc"
  return $rc
}

run_cluster technology 20 /tmp/topics-technology || exit 1
run_cluster health 8 /tmp/topics-health || exit 1
run_cluster film 8 /tmp/topics-film || exit 1
run_cluster literature 8 /tmp/topics-literature || exit 1

log "restarting ES/Kafka/Redis for publish + index rebuild"
docker start podcastark-dev-es podcastark-dev-kafka podcastark-dev-redis >> "$LOG" 2>&1 || true
for attempt in $(seq 1 60); do
  if curl -sf http://127.0.0.1:9200/_cluster/health >/dev/null 2>&1; then
    log "ES ready after $attempt checks"
    break
  fi
  sleep 2
done

log "publishing release=$RUN_ID"
"$VENV" scripts/finalize_topic_release.py --release-id "$RUN_ID" >> "$LOG" 2>&1 || exit 1

log "rebuilding ES from active release"
"$VENV" scripts/rebuild_es_from_active_release.py >> "$LOG" 2>&1 || exit 1

log "ALL DONE"
exit 0