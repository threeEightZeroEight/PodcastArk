"""Spark 离线任务测试（纯 Python，离线；不依赖真实 Java/ES）。"""
import sys

import pytest

from jobs.spark import (
    clean_transcripts,
    common,
    index_builder,
    recommendation_features,
    trend_analysis,
)
from jobs.spark.index_builder import IndexRebuildError, current_version, rebuild_indexes
from services.worker.index_types import IndexEpisodeMeta, IndexSegment, IndexSnapshot
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS,
    SEGMENT_INDEX_ALIAS,
    FakeSearchIndexClient,
    SearchIndexError,
    physical_index,
)


def _snap(episode_id, segment_ids):
    return IndexSnapshot(
        episode=IndexEpisodeMeta(
            episode_id=episode_id, podcast_id="pod", title="T", podcast_title="P",
            duration_sec=10, audio_url="u",
        ),
        segments=[
            IndexSegment(
                segment_id=sid, start_ms=0, end_ms=10, text="t",
                vector=[0.1] * 4, topic_ids=["t1"], topic_names=["N"],
            )
            for sid in segment_ids
        ],
        topic_ids=["t1"],
    )


# ---- common：CLI / 配置 ----

def test_parse_args_builds_run_config():
    config = common.parse_args(["--input", "in", "--output", "out", "--run-id", "run_001"])
    assert (config.input_path, config.output_path, config.run_id) == ("in", "out", "run_001")


def test_parse_args_missing_required_exits():
    with pytest.raises(SystemExit):
        common.parse_args(["--input", "in"])


def test_validate_run_id_rejects_invalid():
    with pytest.raises(common.SparkConfigError):
        common.validate_run_id("bad id!")


def test_spark_session_unavailable_without_pyspark(monkeypatch):
    # 模拟 pyspark 未安装（当前环境已安装 pyspark，但可能缺少 Java）
    monkeypatch.setitem(sys.modules, "pyspark", None)
    monkeypatch.setitem(sys.modules, "pyspark.sql", None)
    with pytest.raises(common.SparkUnavailableError):
        common.spark_session()


def test_not_implemented_helper_carries_reason():
    exc = common.not_implemented("task_x", "原因待确认")
    assert isinstance(exc, NotImplementedError) and "原因待确认" in str(exc)


def test_skeleton_tasks_do_not_invent_rules():
    # topic_clustering 已实现（真实 Spark pipeline），不再是骨架
    for module in (clean_transcripts, trend_analysis, recommendation_features):
        with pytest.raises(NotImplementedError):
            module.main(["--input", "i", "--output", "o", "--run-id", "run_1"])


# ---- index_builder：全量重建与失败边界 ----

def test_rebuild_first_version_writes_physical_and_switches():
    client = FakeSearchIndexClient()
    result = rebuild_indexes(client, [_snap("ep1", ["s1", "s2"]), _snap("ep2", ["s3"])])

    assert result.version == 1 and result.switched
    assert result.episode_docs == 2 and result.segment_docs == 3
    # 写入的是新物理索引，非别名
    assert len(client.documents(physical_index(EPISODE_INDEX_ALIAS, 1))) == 2
    assert len(client.documents(physical_index(SEGMENT_INDEX_ALIAS, 1))) == 3
    # 原子切换：单请求，仅 add（首次无 remove）
    assert client.resolve_alias(EPISODE_INDEX_ALIAS) == "episode_index_v1"
    assert client.resolve_alias(SEGMENT_INDEX_ALIAS) == "segment_index_v1"
    assert len(client.alias_requests) == 1
    assert all("add" in action for action in client.alias_requests[0])


def test_rebuild_next_version_removes_previous_and_keeps_old_index():
    client = FakeSearchIndexClient()
    rebuild_indexes(client, [_snap("ep1", ["s1"])])

    result = rebuild_indexes(client, [_snap("ep1", ["s1"]), _snap("ep2", ["s2"])])
    assert result.version == 2
    assert client.resolve_alias(SEGMENT_INDEX_ALIAS) == "segment_index_v2"
    actions = client.alias_requests[-1]
    assert {"remove": {"index": "segment_index_v1", "alias": SEGMENT_INDEX_ALIAS}} in actions
    assert {"add": {"index": "segment_index_v2", "alias": SEGMENT_INDEX_ALIAS}} in actions
    # 旧版本物理索引未被删除（可回滚）
    assert client.has_index("segment_index_v1") and client.has_index("episode_index_v1")


def test_current_version_reads_alias():
    client = FakeSearchIndexClient()
    assert current_version(client) == 0  # 未建立别名
    rebuild_indexes(client, [_snap("ep1", ["s1"])])
    assert current_version(client) == 1


class _DroppingClient(FakeSearchIndexClient):
    """模拟批量写入不完整（丢弃部分 segment 文档）→ 校验应失败。"""

    def bulk_index(self, index, documents):
        super().bulk_index(index, documents[:1])


def test_validation_failure_does_not_switch_alias():
    client = _DroppingClient()
    with pytest.raises(IndexRebuildError):
        rebuild_indexes(client, [_snap("ep1", ["s1", "s2"])])
    assert client.alias_requests == []  # 未切换
    assert client.aliases == {}  # 别名仍指向旧状态


class _BoomClient(FakeSearchIndexClient):
    def index_document(self, *args, **kwargs):
        raise SearchIndexError("es down")


def test_write_failure_does_not_switch_alias():
    client = _BoomClient()
    with pytest.raises(SearchIndexError):
        rebuild_indexes(client, [_snap("ep1", ["s1"])])
    assert client.alias_requests == []
    assert client.aliases == {}


def test_main_raises_before_real_integration():
    # 测试本意：真实 Spark/ES 集成未实现 ⇒ `main` 必须抛异常、不得假装成功。
    # - 无 Java：SparkUnavailableError（环境不可用）
    # - 有 Java：进入实现后因集成未实现 → NotImplementedError
    with pytest.raises((common.SparkUnavailableError, NotImplementedError)):
        index_builder.main(["--input", "in", "--output", "out", "--run-id", "run_001"])