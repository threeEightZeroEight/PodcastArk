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
    assert body['items'] == [{'id': 'pod', 'name': 'P', 'episode_count': 1}]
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
    assert first['items'] == [{'id': 't1', 'name': 'Current', 'segment_count': 1, 'podcast_count': 1}]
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
    assert TestClient(api_main.app).get('/topics/constellation').json() == {'nodes': [], 'edges': []}


def test_constellation_includes_all_published_topics_and_links_shared_episodes(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ['DATABASE_URL'])
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO topics (id,name,release_id) VALUES ('t1','电影','rel1'),('t2','导演','rel1'),"
            "('alone','文学','rel1'),('empty','无片段','rel1'),('retired','旧主题','rel0')"
        ))
        conn.execute(text("INSERT INTO episodes (id,podcast_id,guid,title,status) VALUES ('ep2','pod','g2','另一集','ANALYZING')"))
        conn.execute(text(
            "INSERT INTO segments (id,episode_id,start_ms,end_ms,text) VALUES "
            "('s2','ep1',1000,2000,'director'),('s3','ep2',0,1000,'literature')"
        ))
        conn.execute(text(
            "INSERT INTO segment_topics (segment_id,topic_id,release_id) VALUES "
            "('s2','t2','rel1'),('s3','alone','rel1'),('s1','alone','rel0'),('s1','retired','rel0')"
        ))
    engine.dispose()
    response = TestClient(api_main.app).get('/topics/constellation')
    assert response.status_code == 200
    graph = response.json()
    assert {node['id']: node['score'] for node in graph['nodes']} == {'t1': 1, 't2': 1, 'alone': 1, 'empty': 0}
    assert graph['edges'] == [{'source': 't1', 'target': 't2', 'type': 'RELATED_TO', 'weight': 1.0}]
