"""Spark 主题聚类测试（纯 Python 核心 + 发布编排离线；真实 Spark 在无 Java 时跳过）。"""
import math
import os
import shutil
import struct

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from jobs.spark import topic_clustering as tc
from jobs.spark.common import SparkConfigError
from jobs.spark.topic_publication import TopicPublicationError
from services.api.app.db import topic_releases as tr
from services.api.app.db.base import Base
from services.api.app.db.topic_releases import TopicReleaseError, active_release_id
from services.api.app.models.topic_release import TopicIndexStatus, TopicReleaseStatus


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


# ---- 纯 Python 核心：BLOB 编解码与校验 ----

def test_decode_valid_roundtrip():
    values = [0.5, -1.0, 0.0, 2.0]
    blob = tc.encode_vector(values)
    decoded, reason = tc.decode_and_validate(blob, 4)
    assert reason is None
    assert decoded == pytest.approx(values)


def test_decode_rejects_missing_bad_length_non_finite_zero():
    assert tc.decode_and_validate(None, 4)[1] == "missing"
    assert tc.decode_and_validate(b"\x00\x00", 4)[1] == "bad_length"
    nan_blob = struct.pack("<4f", 1.0, float("nan"), 0.0, 0.0)
    assert tc.decode_and_validate(nan_blob, 4)[1] == "non_finite"
    zero_blob = struct.pack("<4f", 0.0, 0.0, 0.0, 0.0)
    assert tc.decode_and_validate(zero_blob, 4)[1] == "zero_vector"


# ---- run-scoped ID / 评分换算 ----

def test_topic_id_is_deterministic_and_run_scoped():
    assert tc.topic_id_for("run1", 0) == tc.topic_id_for("run1", 0)
    assert tc.topic_id_for("run1", 0) != tc.topic_id_for("run2", 0)  # 跨 run 不保证相同
    assert tc.topic_id_for("run1", 0) != tc.topic_id_for("run1", 1)
    assert tc.topic_id_for("run1", 0, "health") != tc.topic_id_for("run1", 0, "film")


def test_cosine_from_l2_distance():
    assert tc.cosine_from_l2_distance(0.0) == 1.0
    assert tc.cosine_from_l2_distance(math.sqrt(2)) == pytest.approx(0.0, abs=1e-9)
    assert tc.cosine_from_l2_distance(99.0) == 0.0  # 裁剪下界


# ---- 关键词命名 ----

def test_extract_keywords_chinese_without_space_and_stopwords():
    text = "人工智能 人工智能 发展 的 人工智能 应用"
    keywords = tc.extract_keywords(text, top_n=2)
    assert keywords[0] == "人工" or "智能" in keywords
    assert "的" not in keywords  # 停用词被过滤


def test_cluster_name_falls_back_to_topic_id_when_no_keywords():
    name = tc.cluster_name(3, "run1", ["", "  "])
    assert name == f"topic-{tc.topic_id_for('run1', 3)}"


def test_cluster_name_uses_keywords_when_available():
    name = tc.cluster_name(0, "run1", ["机器学习与深度学习", "机器学习模型"])
    assert "学习" in name or "机器" in name


def test_cluster_name_ctfidf_prefers_distinctive_terms():
    texts = ["心血管 心脏 心脏", "心血管 心脏"]
    global_counts = tc.token_counts(texts + ["人工智能 模型 模型 模型"])
    name = tc.cluster_name(0, "run1", texts, global_counts=global_counts, domain="health")
    assert "心" in name or "血" in name or "脏" in name
    assert "you" not in name and "like" not in name


def test_parser_accepts_domain_and_append():
    args = tc.build_cluster_parser().parse_args([
        "--input", "in", "--output", "out", "--run-id", "run_1",
        "--k", "8", "--domain", "health", "--append",
    ])
    assert args.domain == "health" and args.append is True


# ---- JDBC URL ----

def test_to_jdbc_url_mysql():
    jdbc, props = tc.to_jdbc_url("mysql+pymysql://user:pass@db-host:3306/podcastark")
    assert jdbc == "jdbc:mysql://db-host:3306/podcastark"
    assert props == {"user": "user", "password": "pass", "driver": "com.mysql.cj.jdbc.Driver"}


def test_to_jdbc_url_rejects_unsupported_scheme():
    with pytest.raises(SparkConfigError):
        tc.to_jdbc_url("sqlite:///tmp/x.db")


# ---- CLI 边界 ----

def test_parser_requires_k():
    with pytest.raises(SystemExit):
        tc.build_cluster_parser().parse_args(
            ["--input", "in", "--output", "out", "--run-id", "run_1"]
        )


def test_main_rejects_non_positive_k():
    with pytest.raises(SparkConfigError):
        tc.main(["--input", "mysql+pymysql://u:p@h/db", "--output", "out", "--run-id", "run_1", "--k", "0"])


# ---- 发布编排（不依赖 Spark） ----

def _topic(index, run_id="run1"):
    return tc.StagedTopic(topic_id=tc.topic_id_for(run_id, index), name=f"Topic {index}")


def test_begin_staging_idempotent_and_published_rejected():
    sf = _sf()
    tc.begin_staging(sf, release_id="run1", run_id="run1")
    tc.begin_staging(sf, release_id="run1", run_id="run1")  # 重跑复用
    tc.write_release_topics(sf, release_id="run1", topics=[_topic(0)], topic_vectors=[])
    tc.finalize_release(sf, release_id="run1", rebuild=lambda: None)
    with sf() as s:
        assert tr.get_release(s, "run1").status == TopicReleaseStatus.PUBLISHED
    with pytest.raises(TopicReleaseError):
        tc.begin_staging(sf, release_id="run1", run_id="run1")


def test_finalize_fails_on_empty_release_and_pointer_unchanged():
    sf = _sf()
    tc.begin_staging(sf, release_id="run1", run_id="run1")
    with pytest.raises(TopicReleaseError):
        tc.finalize_release(sf, release_id="run1", rebuild=lambda: None)
    with sf() as s:
        assert active_release_id(s) is None  # 未切换
        assert tr.get_release(s, "run1").status == TopicReleaseStatus.STAGING


def test_write_topics_writes_topic_vectors_isolated_by_release():
    sf = _sf()
    tc.begin_staging(sf, release_id="run1", run_id="run1")
    topic = _topic(0)
    tc.write_release_topics(
        sf, release_id="run1", topics=[topic], topic_vectors=[(topic.topic_id, [0.1, 0.2])]
    )
    with sf() as s:
        from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding

        stored = s.get(VectorEmbedding, f"TOPIC_{topic.topic_id}")
        assert stored is not None and stored.kind == EmbeddingKind.TOPIC and stored.dim == 2


def test_finalize_rebuild_failure_keeps_pointer_and_is_recoverable():
    sf = _sf()
    tc.begin_staging(sf, release_id="run1", run_id="run1")
    tc.write_release_topics(sf, release_id="run1", topics=[_topic(0)])

    def _boom():
        raise RuntimeError("es down")

    with pytest.raises(TopicPublicationError):
        tc.finalize_release(sf, release_id="run1", rebuild=_boom)
    with sf() as s:
        release = tr.get_release(s, "run1")
        assert release.status == TopicReleaseStatus.PUBLISHED      # 指针未回滚
        assert release.index_status == TopicIndexStatus.FAILED
        assert active_release_id(s) == "run1"

    # 幂等重试恢复
    from jobs.spark.topic_publication import retry_index_rebuild

    result = retry_index_rebuild(sf, release_id="run1", rebuild=lambda: None)
    assert result.index_status == "READY"


def test_mark_staging_failed_only_for_staging():
    sf = _sf()
    tc.begin_staging(sf, release_id="run1", run_id="run1")
    tc.mark_staging_failed(sf, release_id="run1", error="boom")
    tc.mark_staging_failed(sf, release_id="run1", error="again")  # 已 FAILED 不再变更
    with sf() as s:
        assert tr.get_release(s, "run1").status == TopicReleaseStatus.FAILED
        assert active_release_id(s) is None


# ---- 真实 Spark（无 Java / 无 pyspark 时跳过，如实报告未验证） ----

def _spark_available() -> bool:
    if shutil.which("java") is None and not os.environ.get("JAVA_HOME"):
        return False
    try:
        from pyspark.sql import SparkSession

        session = SparkSession.builder.master("local[1]").appName("check").getOrCreate()
        session.stop()
        return True
    except Exception:  # noqa: BLE001
        return False


def test_decode_and_kmeans_end_to_end_synthetic():
    """合成数据端到端：BLOB → 特征 → KMeans。需真实 Java/Spark。"""
    if not _spark_available():
        pytest.skip("无 Java/Spark 运行环境，跳过真实 Spark 端到端验证")
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.master("local[1]").appName("tc-e2e").getOrCreate()
    try:
        rows = [
            ("s1", "机器 学习", tc.encode_vector([1.0, 0.0, 0.0, 0.0])),
            ("s2", "机器 学习", tc.encode_vector([0.9, 0.1, 0.0, 0.0])),
            ("s3", "美食 旅行", tc.encode_vector([0.0, 0.0, 1.0, 0.0])),
            ("s4", "美食 旅行", tc.encode_vector([0.0, 0.1, 0.9, 0.0])),
        ]
        df = spark.createDataFrame(rows, ["segment_id", "text", "embedding"])
        features, valid_count, skipped = tc.prepare_features(spark, df, dim=4, seed=1)
        assert valid_count == 4 and skipped == 0
        predictions, centers = tc.run_kmeans(features, k=2, seed=1)
        assert predictions.select("cluster").distinct().count() == 2
        assert len(centers) == 2
    finally:
        spark.stop()