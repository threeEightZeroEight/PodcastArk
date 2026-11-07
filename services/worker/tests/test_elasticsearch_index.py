"""真实 ES 客户端适配测试（注入 fake ES 对象；不连真实 ES）。"""
import pytest

from services.worker.elasticsearch_index import ElasticsearchIndexClient
from services.worker.search_index import SearchIndexError


class _FakeIndices:
    def __init__(self):
        self.created = []
        self.aliases = []
        self.existing = set()
        self.fail = None
        self.refreshed = []

    def refresh(self, index):
        if self.fail == "refresh":
            raise RuntimeError("boom")
        self.refreshed.append(index)

    def exists(self, index):
        if self.fail == "exists":
            raise RuntimeError("boom")
        return index in self.existing

    def create(self, index, mappings=None):
        if self.fail == "create":
            raise RuntimeError("boom")
        self.created.append((index, mappings))
        self.existing.add(index)

    def update_aliases(self, actions):
        if self.fail == "alias":
            raise RuntimeError("boom")
        self.aliases.append(actions)

    def get_alias(self, name):
        if self.fail == "alias":
            raise RuntimeError("boom")
        return {f"{name}_v1": {"aliases": {name: {}}}}


class _FakeES:
    def __init__(self, *, fail_index=None):
        self.indices = _FakeIndices()
        self.docs = []
        self.fail_index = fail_index

    def index(self, index, id=None, document=None):
        if self.fail_index:
            raise RuntimeError("boom")
        self.docs.append((index, id, document))


def test_requires_url():
    with pytest.raises(ValueError):
        ElasticsearchIndexClient("")
    with pytest.raises(ValueError):
        ElasticsearchIndexClient("   ")


def test_create_index_idempotent_and_error_wrapped():
    fake = _FakeES()
    client = ElasticsearchIndexClient("http://localhost:9200", client=fake)
    client.create_index("idx", {"properties": {}})
    client.create_index("idx", {})  # 已存在 → 不重复创建
    assert fake.indices.created == [("idx", {"properties": {}})]
    assert client.has_index("idx") is True

    broken = _FakeES()
    broken.indices.fail = "create"
    with pytest.raises(SearchIndexError):
        ElasticsearchIndexClient("http://x", client=broken).create_index("idx")


def test_index_document_alias_and_resolve():
    fake = _FakeES()
    client = ElasticsearchIndexClient("http://x", client=fake)
    client.index_document("idx", "d1", {"a": 1})
    assert fake.docs == [("idx", "d1", {"a": 1})]
    client.update_aliases([{"add": {"index": "idx_v1", "alias": "idx"}}])
    assert fake.indices.aliases
    assert client.resolve_alias("idx") == "idx_v1"


def test_resolve_alias_missing_returns_name():
    fake = _FakeES()
    fake.indices.fail = "alias"
    assert ElasticsearchIndexClient("http://x", client=fake).resolve_alias("nope") == "nope"


def test_bulk_index_uses_helpers(monkeypatch):
    import elasticsearch.helpers as helpers

    captured = {}
    monkeypatch.setattr(helpers, "bulk", lambda client, actions: captured.update(actions=list(actions)))
    ElasticsearchIndexClient("http://x", client=_FakeES()).bulk_index(
        "idx", [("d1", {"a": 1}), ("d2", {"a": 2})]
    )
    assert captured["actions"] == [
        {"_index": "idx", "_id": "d1", "_source": {"a": 1}},
        {"_index": "idx", "_id": "d2", "_source": {"a": 2}},
    ]


def test_document_error_wrapped():
    with pytest.raises(SearchIndexError):
        ElasticsearchIndexClient("http://x", client=_FakeES(fail_index=True)).index_document("i", "d", {})


def test_refresh_makes_writes_visible_and_wraps_backend_errors():
    fake = _FakeES()
    client = ElasticsearchIndexClient("http://x", client=fake)
    client.refresh("segment_index")
    assert fake.indices.refreshed == ["segment_index"]
    fake.indices.fail = "refresh"
    with pytest.raises(SearchIndexError, match="ES 刷新失败"):
        client.refresh("segment_index")

class _FakeSearchES:
    def __init__(self, *, fail=False):
        self.calls = []
        self.fail = fail

    def search(self, index, **params):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((index, params))
        return {"hits": {"hits": []}}


def test_search_forwards_params():
    fake = _FakeSearchES()
    client = ElasticsearchIndexClient("http://x", client=fake)
    out = client.search("segment_index", {"query": {"match_all": {}}, "size": 5, "from_": 0})
    assert out == {"hits": {"hits": []}}
    assert fake.calls == [("segment_index", {"query": {"match_all": {}}, "size": 5, "from_": 0})]


def test_search_error_wrapped():
    with pytest.raises(SearchIndexError):
        ElasticsearchIndexClient("http://x", client=_FakeSearchES(fail=True)).search("idx", {})
