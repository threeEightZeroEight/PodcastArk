from fastapi.testclient import TestClient

from services.api.app.metrics import SearchMetrics
from services.api.app import main as api_main
from services.worker.search_index import FakeSearchIndexClient
from services.api.tests.test_api_min import _prepare


def test_p95_is_absent_until_observed_and_uses_a_bounded_window():
    metrics = SearchMetrics(capacity=3)
    assert metrics.snapshot()['search_latency_p95_ms'] is None
    for value in [9999, 10, 20, 30]:
        metrics.observe(value)
    assert metrics.snapshot()['search_latency_p95_ms'] == 30
    assert metrics.snapshot()['search_sample_count'] == 3


def test_only_successful_searches_are_measured_and_reported(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(api_main, 'SEARCH_METRICS', SearchMetrics())
    monkeypatch.setattr(api_main, '_open_search_client', lambda: FakeSearchIndexClient())
    monkeypatch.delenv('ES_URL', raising=False)
    client = TestClient(api_main.app)
    assert client.get('/admin/stats').json()['search_latency_p95_ms'] is None
    assert client.get('/search', params={'q': 'Python', 'mode': 'keyword'}).status_code == 200
    assert client.get('/search', params={'q': ' '}).status_code == 422
    stats = client.get('/admin/stats').json()
    assert stats['search_sample_count'] == 1
    assert stats['search_latency_p95_ms'] > 0
    assert stats['search_backend_available'] is False
    assert stats['search_latency_scope'] == 'process_last_1000_successful_searches'
