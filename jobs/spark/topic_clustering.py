"""Spark 全局主题聚类（`topic_clustering.py`，OP-015）。

- **核心算法**：PySpark **MLlib KMeans**（真实 DataFrame 分布式计算，非纯 Python 循环）。
  输入：`segments JOIN episodes JOIN vector_embeddings(kind='SEGMENT')`（JDBC 读 MySQL）。
- **纯 Python 核心**（可离线测试）：BLOB 解码与校验、run-scoped `topic_id`、关键词命名、评分换算、JDBC URL 转换、发布编排（staging→校验→发布）。
- **发布**：复用 `services/api/app/db/topic_releases.py` + `jobs/spark/topic_publication.py`；
  先建 STAGING release → 写入 topics / TOPIC 向量 / segment_topics → 校验 → 切指针 → ES 重建。
  失败保留旧版本可用；`segment_topics` 由 Spark **分区并行 JDBC 写入**（不全量收集到 Driver）。
- **命名**：离线关键词 Top-N（中文 2-gram + 英文词，内置最小停用词表）；无法提取 → `topic-{id}`。
- **评分**：`score` = 该 segment 向量与所属质心的**余弦相似度**（由 L2 归一化向量欧氏距离换算）。
- **未接入**：真实 embedding（当前仅有 Fake 向量）、真实 ES 客户端。真实 Spark 运行需 Java。
"""
from __future__ import annotations

import hashlib
import math
import re
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from jobs.spark.common import (
    SparkConfigError,
    build_parser,
    spark_session,
    validate_run_id,
)
from jobs.spark.topic_publication import (
    PublicationResult,
    publish_release_and_rebuild,
)
from services.api.app.db import topic_releases as tr
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding

EMBEDDING_DIM = 1024
DEFAULT_SEED = 42
DEFAULT_MAX_ITER = 20
DEFAULT_TOP_N = 3
DEFAULT_SAMPLE_PER_CLUSTER = 200
CENTROID_MODEL = "kmeans-centroid"

# 内置停用词表（中文虚词/口语 + 英文口语填充词；非权威词表，仅用于离线关键词回退）。
# 第二批中文语料加入后，必须过滤口语填充词，否则主题名会退化为“你/我/就是”等。
STOPWORDS = frozenset(
    {
        "的", "了", "是", "在", "我", "你", "他", "她", "它", "我们", "你们", "他们",
        "这", "那", "和", "与", "及", "或", "而", "就", "都", "也", "还", "很", "要",
        "会", "能", "可以", "一个", "一种", "什么", "怎么", "为什么", "如果", "因为",
        "所以", "但是", "然后", "就是", "其实", "这样", "那样", "时候", "自己",
        "这个", "那个", "这些", "那些", "这么", "那么", "只是", "不是", "没有",
        "觉得", "知道", "感觉", "认为", "可能", "应该", "需要", "进行", "一些",
        "真的", "非常", "特别", "比较", "东西", "事情", "问题", "方面", "地方",
        "现在", "今天", "其实", "大家", "朋友", "老师", "我们", "咱们",
        # 繁体中文（小宇宙/部分节目转写为繁体，必须同时过滤，否则主题名会残留
        # “一個/這個/那個/的一/是一/因為” 等高频虚词）
        "這個", "那個", "一個", "一種", "這些", "那些", "這麼", "那麼", "的一",
        "是一", "因為", "所以", "但是", "然後", "就是", "其實", "這樣", "那樣",
        "時候", "自己", "覺得", "知道", "感覺", "認為", "可能", "應該", "需要",
        "進行", "一些", "真的", "非常", "特別", "比較", "東西", "事情", "問題",
        "方面", "地方", "現在", "今天", "大家", "朋友", "老師", "我們", "你們",
        "他們", "可以", "什麼", "怎麼", "為什麼", "如果", "很多", "有一", "還是",
        "以及", "對於", "關於", "透過", "讓", "給", "跟", "從", "到", "裡", "內",
        "外", "時", "間", "們", "沒有", "不是", "只是", "還有", "而且", "或者",
        "the", "a", "an", "and", "or", "but", "to", "of", "in", "on", "for", "is",
        "are", "was", "were", "be", "it", "this", "that", "with", "as", "at", "by",
        "you", "your", "we", "our", "they", "their", "i", "me", "my", "he", "she",
        "like", "so", "just", "really", "yeah", "okay", "right", "know", "think",
        "don", "doesn", "didn", "can", "will", "would", "could", "should", "have",
        "has", "had", "do", "does", "did", "not", "if", "then", "there", "here",
        "what", "which", "who", "how", "why", "when", "where", "about", "from",
        "up", "down", "out", "into", "over", "also", "very", "much", "more",
    }
)

_DOMAIN_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9]+")
_RELEASE_COLUMNS = ("segment_id", "topic_id", "score", "release_id")


# ---------------------------------------------------------------------------
# 纯 Python 核心（可离线测试）
# ---------------------------------------------------------------------------


def topic_id_for(run_id: str, cluster_index: int, domain: Optional[str] = None) -> str:
    """run/domain-scoped 主题 id（不同 run/领域的同一簇下标不保证同 id）。"""
    key = f"{run_id}:{domain}:{cluster_index}" if domain else f"{run_id}:{cluster_index}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def cosine_from_l2_distance(distance: float) -> float:
    """L2 归一化向量间的欧氏距离 → 余弦相似度（恒等 `1 - d²/2`），裁剪到 [0,1]。"""
    value = 1.0 - (distance * distance) / 2.0
    return max(0.0, min(1.0, value))


def decode_and_validate(blob, dim: int) -> Tuple[Optional[List[float]], Optional[str]]:
    """BLOB → float 列表；无效返回 `(None, 原因)`（missing/bad_length/non_finite/zero_vector）。"""
    if blob is None:
        return None, "missing"
    if len(blob) != 4 * dim:
        return None, "bad_length"
    values = list(struct.unpack(f"<{dim}f", blob))
    for value in values:
        if not math.isfinite(value):
            return None, "non_finite"
    if all(value == 0.0 for value in values):
        return None, "zero_vector"
    return values, None


def encode_vector(values: Sequence[float]) -> bytes:
    """float32 小端 BLOB（与在线 Analyzer 写入格式一致）。"""
    return struct.pack(f"<{len(values)}f", *values)


def _iter_tokens(text: str, stopwords) -> List[str]:
    """中文切 2-gram、英文按词，过滤停用词；返回 token 列表。"""
    tokens: List[str] = []
    for match in _TOKEN_RE.finditer(text or ""):
        token = match.group(0)
        if token.isascii():
            lowered = token.lower()
            if lowered not in stopwords:
                tokens.append(lowered)
        else:
            for index in range(len(token) - 1):
                gram = token[index : index + 2]
                if gram not in stopwords:
                    tokens.append(gram)
    return tokens


def token_counts(texts: Sequence[str], *, stopwords=frozenset(STOPWORDS)) -> Dict[str, int]:
    """统计一组文本的 token 频次（用于 c-TF-IDF 的全局/簇内计数）。"""
    counts: Dict[str, int] = {}
    for text in texts:
        for token in _iter_tokens(text, stopwords):
            counts[token] = counts.get(token, 0) + 1
    return counts


def extract_keywords(
    text: str, *, top_n: int = DEFAULT_TOP_N, stopwords=frozenset(STOPWORDS)
) -> List[str]:
    """离线关键词 Top-N（原始词频）：中文 2-gram、英文按词，过滤停用词。"""
    counts = token_counts([text], stopwords=stopwords)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [token for token, _ in ranked[:top_n]]


def extract_keywords_ctfidf(
    texts: Sequence[str],
    *,
    global_counts: Dict[str, int],
    top_n: int = DEFAULT_TOP_N,
    stopwords=frozenset(STOPWORDS),
) -> List[str]:
    """簇内相对高频（c-TF-IDF）：本簇词频 × log(1 + 全库词频/该词词频)。

    比原始词频更能区分“本簇特有”的词，避免每个簇都出现 you/like/so 这类口语词。
    """
    cluster_counts = token_counts(texts, stopwords=stopwords)
    if not cluster_counts:
        return []
    cluster_total = sum(cluster_counts.values()) or 1
    corpus_total = sum(global_counts.values()) or 1
    scored = []
    for token, count in cluster_counts.items():
        global_count = max(global_counts.get(token, 1), 1)
        tf = count / cluster_total
        idf = math.log(1.0 + corpus_total / global_count)
        scored.append((tf * idf, count, token))
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [token for _score, _count, token in scored[:top_n]]


def cluster_name(
    cluster_index: int,
    run_id: str,
    texts: Sequence[str],
    *,
    top_n: int = DEFAULT_TOP_N,
    stopwords=frozenset(STOPWORDS),
    global_counts: Optional[Dict[str, int]] = None,
    domain: Optional[str] = None,
) -> str:
    """簇名称：优先 c-TF-IDF，无全局计数则退回词频；无关键词 → `topic-{id}`。"""
    if not texts:
        keywords = []
    elif global_counts:
        keywords = extract_keywords_ctfidf(
            texts, global_counts=global_counts, top_n=top_n, stopwords=stopwords
        )
    else:
        keywords = extract_keywords(" ".join(texts), top_n=top_n, stopwords=stopwords)
    return "/".join(keywords) if keywords else f"topic-{topic_id_for(run_id, cluster_index, domain)}"


def to_jdbc_url(database_url: str) -> Tuple[str, Dict[str, str]]:
    """SQLAlchemy URL → (JDBC URL, 连接属性)。"""
    parsed = urlparse(database_url)
    dialect = parsed.scheme.split("+")[0]
    if dialect not in ("mysql", "postgresql"):
        raise SparkConfigError(f"不支持的数据库方言：{parsed.scheme!r}")
    host = parsed.hostname or "localhost"
    port = parsed.port or (3306 if dialect == "mysql" else 5432)
    database = (parsed.path or "/").lstrip("/")
    jdbc = f"jdbc:{dialect}://{host}:{port}/{database}"
    properties: Dict[str, str] = {}
    if parsed.username:
        properties["user"] = parsed.username
    if parsed.password:
        properties["password"] = parsed.password
    if dialect == "mysql":
        properties["driver"] = "com.mysql.cj.jdbc.Driver"
    return jdbc, properties


# ---------------------------------------------------------------------------
# 发布编排（可离线测试，不依赖 Spark）
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StagedTopic:
    topic_id: str
    name: str
    domain: Optional[str] = None


def begin_staging(session_factory, *, release_id: str, run_id: str) -> None:
    """创建/复用 STAGING release（重跑幂等）。"""
    with session_factory() as session:
        tr.begin_release(session, release_id=release_id, run_id=run_id)
        session.commit()


def write_release_topics(
    session_factory,
    *,
    release_id: str,
    topics: Sequence[StagedTopic],
    topic_vectors: Sequence[Tuple[str, Sequence[float]]] = (),
    model: str = CENTROID_MODEL,
) -> None:
    """写入该 release 的 topics（k 行，driver 侧）与其 TOPIC 向量。

    `vector_embeddings.id = f"TOPIC_{topic_id}"`，`topic_id` run-scoped 唯一 → 不覆盖其它 release。
    """
    with session_factory() as session:
        for topic in topics:
            tr.add_topic(
                session,
                release_id=release_id,
                topic_id=topic.topic_id,
                name=topic.name,
                embedding_id=f"TOPIC_{topic.topic_id}",
                domain=topic.domain,
            )
        for topic_id, vector in topic_vectors:
            session.add(
                VectorEmbedding(
                    id=f"TOPIC_{topic_id}",
                    ref_id=topic_id,
                    kind=EmbeddingKind.TOPIC,
                    dim=len(vector),
                    model=model,
                    embedding=encode_vector(vector),
                )
            )
        session.commit()


def finalize_release(session_factory, *, release_id: str, rebuild) -> PublicationResult:
    """校验并发布该 release（切指针 → ES 重建）。校验失败 → 指针不变、不切版本。"""
    with session_factory() as session:
        tr.validate_release(session, release_id)
        session.commit()
    return publish_release_and_rebuild(session_factory, release_id=release_id, rebuild=rebuild)


def mark_staging_failed(session_factory, *, release_id: str, error: str) -> None:
    """staging/校验阶段失败 → 标记 FAILED（仅当仍为 STAGING；已发布则不动指针）。"""
    with session_factory() as session:
        release = tr.get_release(session, release_id)
        if release is not None and release.status.value == "STAGING":
            tr.mark_release_failed(session, release_id, error)
        session.commit()


def _es_rebuild_stub() -> None:
    raise RuntimeError("真实 Elasticsearch 客户端尚未接入（需另行批准）；索引状态将记为 FAILED")


# ---------------------------------------------------------------------------
# Spark pipeline（延迟 import pyspark；真实运行需 Java）
# ---------------------------------------------------------------------------


def read_segment_vectors(spark, jdbc_url: str, properties: Dict[str, str], *, domain: Optional[str] = None):
    """JDBC 读取 segment + podcast_id + 文本 + SEGMENT 向量（BLOB）。

    `domain` 非空时只读 `podcasts.category = domain` 的片段，用于按领域分开聚类。
    """
    filter_sql = ""
    if domain:
        if not _DOMAIN_RE.match(domain):
            raise SparkConfigError(f"非法 domain：{domain!r}")
        filter_sql = f" WHERE e.podcast_id IN (SELECT id FROM podcasts WHERE category = '{domain}')"
    query = (
        "(SELECT s.id AS segment_id, s.text AS text, e.podcast_id AS podcast_id, "
        "v.embedding AS embedding, v.dim AS dim "
        "FROM segments s "
        "JOIN episodes e ON e.id = s.episode_id "
        "JOIN vector_embeddings v ON v.ref_id = s.id AND v.kind = 'SEGMENT'"
        + filter_sql
        + ") AS cluster_input"
    )
    return spark.read.jdbc(url=jdbc_url, table=query, properties=properties)


def prepare_features(spark, dataframe, *, dim: int = EMBEDDING_DIM, seed: int = DEFAULT_SEED):
    """解码/校验向量 → `array<float>` → 归一化特征；返回 (features_df, 有效数, 跳过数)。

    无效（缺失/长度错/非有限/全零）向量被**剔除并计数**，绝不当作零向量。
    """
    from pyspark.ml.feature import Normalizer
    from pyspark.ml.linalg import Vectors, VectorUDT
    from pyspark.sql import functions as F

    def _decode(blob):
        values, _reason = decode_and_validate(blob, dim)
        if values is None:
            return None
        return Vectors.dense(values)

    # 直接产出 MLlib 向量列（VectorUDT），避免 VectorAssembler 不接受 array<float>
    decode_udf = F.udf(_decode, VectorUDT())
    decoded = dataframe.withColumn("vector", decode_udf(F.col("embedding")))
    total = decoded.count()
    valid = decoded.filter(F.col("vector").isNotNull())
    valid_count = valid.count()
    skipped = total - valid_count

    normalized = Normalizer(p=2.0, inputCol="vector", outputCol="features")
    features = normalized.transform(valid)
    return features, valid_count, skipped


def run_kmeans(features, *, k: int, seed: int = DEFAULT_SEED, max_iter: int = DEFAULT_MAX_ITER):
    """MLlib KMeans（真实分布式）；返回带 `cluster` 列的 DataFrame 与质心。"""
    from pyspark.ml.clustering import KMeans

    model = KMeans(
        featuresCol="features", predictionCol="cluster", k=k, seed=seed, maxIter=max_iter
    ).fit(features)
    return model.transform(features), model.clusterCenters()


def collect_cluster_texts(predictions, *, k: int, sample_per_cluster: int = DEFAULT_SAMPLE_PER_CLUSTER, seed: int = DEFAULT_SEED) -> Dict[int, List[str]]:
    """每簇取有限样本文本到 driver（k × N 行，受控；**不**收集全量）。"""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    window = Window.partitionBy("cluster").orderBy(F.rand(seed))
    sampled = (
        predictions.withColumn("rank", F.row_number().over(window))
        .filter(F.col("rank") <= sample_per_cluster)
        .select("cluster", "text")
    )
    result: Dict[int, List[str]] = {}
    for row in sampled.collect():
        result.setdefault(int(row["cluster"]), []).append(row["text"])
    return result


def write_segment_topics(spark, predictions, centers, *, jdbc_url, properties, release_id, run_id, k, domain=None):
    """把 (segment_id, topic_id, score, release_id) **分区并行**写入 `segment_topics`。

    `score` = 与所属质心的余弦相似度（明确含义，非概率）。
    """
    from pyspark.sql import functions as F
    from pyspark.sql.types import DoubleType

    center_list = [list(map(float, center)) for center in centers]
    cluster_to_topic = {index: topic_id_for(run_id, index, domain) for index in range(k)}

    topic_map = F.create_map(
        *[item for pair in [(F.lit(key), F.lit(value)) for key, value in cluster_to_topic.items()] for item in pair]
    )
    score_udf = F.udf(lambda values, cluster: float(cosine_from_l2_distance(
        math.sqrt(sum((a - b) ** 2 for a, b in zip(list(values), center_list[int(cluster)])))
    )), DoubleType())

    assignments = (
        predictions.select("segment_id", "features", "cluster")
        .withColumn("topic_id", topic_map[F.col("cluster")])
        .withColumn("score", score_udf(F.col("features"), F.col("cluster")))
        .withColumn("release_id", F.lit(release_id))
        .select("segment_id", "topic_id", "score", "release_id")
    )
    assignments.write.jdbc(url=jdbc_url, table="segment_topics", mode="append", properties=properties)
    return assignments


def write_summary(spark, output_path: str, topics: Sequence[StagedTopic], sizes: Dict[int, int]) -> None:
    """聚类摘要写入 `--output`（Parquet；仅 k 行）。"""
    rows = [
        (topic.topic_id, topic.name, topic.domain, int(sizes.get(index, 0)))
        for index, topic in enumerate(topics)
    ]
    spark.createDataFrame(rows, ["topic_id", "name", "domain", "size"]).write.mode("overwrite").parquet(output_path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_cluster_parser(prog: Optional[str] = None):
    parser = build_parser(prog)
    parser.add_argument("--k", type=int, required=True, help="聚类数（必填；> 0 且 ≤ 有效样本数）")
    parser.add_argument(
        "--domain",
        default=None,
        help="只聚类某个领域（health/film/literature/technology）；缺省为全库",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="只写入 staging，不发布；多领域写入同一 release 时使用，最后再单独 finalize",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`spark-submit ... --input <DATABASE_URL> --output <parquet> --run-id <id> --k <N> [--domain health] [--append]`"""
    namespace = build_cluster_parser(prog="topic_clustering").parse_args(argv)
    run_id = validate_run_id(namespace.run_id)
    if namespace.k <= 0:
        raise SparkConfigError(f"--k 必须 > 0，收到 {namespace.k}")
    domain = (namespace.domain or "").strip() or None
    if domain and not _DOMAIN_RE.match(domain):
        raise SparkConfigError(f"非法 domain：{domain!r}")

    spark = spark_session("podcastark-topic-clustering")  # 无 Java → 抛出（如实失败）
    jdbc_url, properties = to_jdbc_url(namespace.input)

    dataframe = read_segment_vectors(spark, jdbc_url, properties, domain=domain)
    features, valid_count, skipped = prepare_features(spark, dataframe, dim=EMBEDDING_DIM, seed=DEFAULT_SEED)
    if valid_count == 0:
        raise SparkConfigError(f"领域 {domain or '全库'} 无有效向量样本，无法聚类")
    if namespace.k > valid_count:
        raise SparkConfigError(f"--k({namespace.k}) 超过有效样本数({valid_count})")

    predictions, centers = run_kmeans(features, k=namespace.k, seed=DEFAULT_SEED, max_iter=DEFAULT_MAX_ITER)
    cluster_texts = collect_cluster_texts(predictions, k=namespace.k, seed=DEFAULT_SEED)
    global_counts = token_counts(
        [text for texts in cluster_texts.values() for text in texts],
        stopwords=STOPWORDS,
    )
    topics = [
        StagedTopic(
            topic_id=topic_id_for(run_id, index, domain),
            name=cluster_name(
                index,
                run_id,
                cluster_texts.get(index, []),
                global_counts=global_counts,
                domain=domain,
            ),
            domain=domain,
        )
        for index in range(namespace.k)
    ]
    topic_vectors = [(topic.topic_id, centers[index]) for index, topic in enumerate(topics)]
    sizes = {index: len(cluster_texts.get(index, [])) for index in range(namespace.k)}

    session_factory, engine = _session_factory(namespace.input)
    try:
        begin_staging(session_factory, release_id=run_id, run_id=run_id)
        write_release_topics(
            session_factory, release_id=run_id, topics=topics, topic_vectors=topic_vectors
        )
        write_segment_topics(
            spark, predictions, centers, jdbc_url=jdbc_url, properties=properties,
            release_id=run_id, run_id=run_id, k=namespace.k, domain=domain,
        )
        write_summary(spark, namespace.output, topics, sizes)
    except Exception as exc:  # noqa: BLE001 - staging 失败需标记并上抛
        mark_staging_failed(session_factory, release_id=run_id, error=f"{type(exc).__name__}: {exc}")
        raise

    if namespace.append:
        print(f"staged release={run_id} domain={domain} topics={namespace.k} (not published)")
    else:
        finalize_release(session_factory, release_id=run_id, rebuild=_es_rebuild_stub)
    engine.dispose()
    return 0


def _session_factory(database_url: str):
    from services.api.app.db.session import session_factory_from_env

    return session_factory_from_env({"DATABASE_URL": database_url})