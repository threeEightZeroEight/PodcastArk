import os

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.tests.test_api_min import _prepare


def test_catalog_lists_podcasts_without_requiring_transcripts(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    client = TestClient(api_main.app)
    body = client.get('/podcasts').json()
    assert body['total'] == 1
    assert body['items'] == [{'id': 'pod', 'name': 'P', 'category': None, 'episode_count': 1}]
    assert client.get('/podcasts', params={'offset': 1}).json()['items'] == []
    assert client.get('/podcasts', params={'limit': 0}).status_code == 422


def test_topics_only_expose_current_release_counts(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ['DATABASE_URL'])
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO topics (id,name,release_id) VALUES ('t1','Current','rel1'),('old','Old','rel0'),('zero','Unused','rel1')"))
        conn.execute(text("INSERT INTO segment_topics (segment_id,topic_id,release_id) VALUES ('old-segment','t1','rel0')"))
    engine.dispose()
    client = TestClient(api_main.app)
    first = client.get('/topics', params={'limit': 1}).json()
    assert first['release_id'] == 'rel1' and first['total'] == 2
    assert first['items'] == [{'id': 't1', 'name': 'Current', 'domain': None, 'segment_count': 1}]
    assert client.get('/topics', params={'limit': 1, 'offset': 1}).json()['items'][0]['id'] == 'zero'
    assert client.get('/topics', params={'offset': -1}).status_code == 422


def test_unpublished_topics_are_not_exposed(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ['DATABASE_URL'])
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM topic_active_release'))
    engine.dispose()
    body = TestClient(api_main.app).get('/topics').json()
    assert body['items'] == [] and body['release_id'] is None and body['total'] == 0
