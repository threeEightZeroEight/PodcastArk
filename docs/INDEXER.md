# PodcastArk incremental Kafka indexer (Member B)

This consumer listens to upstream Kafka events. It does not download audio,
run Whisper, run Spark, create embeddings, or modify upstream MySQL.
The active MySQL topic release and existing BGE-M3 1024-dimensional vectors
remain the source of truth.

## Two-stage indexing

1. EpisodeDiscovered from topic podcast.episode.discovered:
   reread episode + podcast metadata from MySQL; upsert an episode document
   into alias episode_index with its deterministic episode ID.
2. IndexUpdated from topic podcast.index.updated:
   reread full snapshot for that episode, validate that every segment has a
   finite 1024-dimensional vector, update episode topic IDs and bulk upsert
   segments into alias segment_index by their deterministic IDs.

Events SegmentAnalyzed and JobFailed are not full-index triggers.
Elasticsearch must have aliases episode_index and segment_index with
prepared IK and dense_vector mappings. The consumer fails before writing if
they are missing, preventing accidental dynamic mapping creation.

## Delivery and failure semantics

At-least-once delivery. Kafka auto-commit is disabled and a message offset
is synchronously committed only after all Elasticsearch writes succeed.
A stale EpisodeDiscovered event observed after an episode is already
INDEXED is acknowledged without replacing the completed metadata document;
this protects topic IDs across different Kafka topic delivery orders.
Repeated deliveries overwrite document IDs without duplication. Kafka and
Elasticsearch are not transactionally coupled; exactly-once delivery is
NOT guaranteed. Malformed events or failed indexing stop processing and
leave the offset uncommitted for operator repair and restart. A DLQ
and automatic poisoned-event recovery are future enhancements.

## Restore an existing handover (without Kafka)

See docs/DOWNSTREAM.md: restore podcastark-handover/podcastark.sql, create
Elasticsearch IK/dense_vector mappings and aliases, rebuild Elasticsearch
from MySQL using scripts/rebuild_es_from_active_release.py, then launch API.
The handover ES segment JSON lacks text_vector; directly importing it does
not restore usable semantic search. Do not compute vectors again.

Full rebuild only includes episodes with status INDEXED. To make metadata-only
search cover other episodes (e.g., the one failed handover episode), run AFTER
the full rebuild from the API container:

    docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml exec api python -m services.indexer.backfill --dry-run
    docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml exec api python -m services.indexer.backfill

This appends metadata docs to episode_index, leaving indexed episode topic IDs,
segment_index and all stored embeddings intact.

## Optional incremental deployment (only if Kafka is available)

The downstream Compose stack does not launch Kafka. Reuse an existing
upstream broker, whose advertised listeners MUST be reachable inside
Docker. A localhost listener on the Windows host is not the same as
localhost in a container. host.docker.internal:9092 works only if the
broker is configured to advertise an appropriate host-reachable address.

1. Copy infra/downstream.env.example to infra/downstream.env; configure DB,
   Elasticsearch and KAFKA_BOOTSTRAP (leave it unset for normal web/API).
2. Restore MySQL and ES from handover first.
3. Start the optional indexer Compose profile:

    docker compose --env-file infra/downstream.env -f infra/docker-compose.downstream.yml --profile incremental up -d --build indexer

4. Inspect indexer logs and the two ES alias document counts.

Alternative local CLI with confluent-kafka==2.16.0 installed:

    python -m services.indexer.consumer --bootstrap 127.0.0.1:9092 --database-url mysql+pymysql://user:pass@127.0.0.1:3307/podcastark_downstream --es-url http://127.0.0.1:9200

Choose offset reset earliest to replay available events for a new consumer
group, or latest to handle future events only. Existing committed group
offsets take precedence over either option. Replaying a full old feed may
trigger expensive database scans and bulk re-indexing.

Offline verification: python -m pytest services/indexer/tests -q
Live verification still requires Kafka, MySQL, Elasticsearch and a new event;
offline test success alone does not prove operational deployment.
