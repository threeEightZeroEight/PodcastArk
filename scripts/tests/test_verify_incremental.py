from scripts.verify_incremental import replay_events, ensure_topics
from services.worker.events import EVENT_INDEX_UPDATED, EVENT_EPISODE_DISCOVERED
from services.indexer.consumer import parse_index_event
from services.worker.events import TOPIC_BY_EVENT_TYPE
import json
from types import SimpleNamespace


def test_replay_uses_existing_ids_and_repeats_the_identical_ready_event():
    events = replay_events('existing-indexed', 'existing-untranscribed')
    assert events[0] == events[-1]
    assert [event['event_type'] for event in events] == [EVENT_INDEX_UPDATED, EVENT_EPISODE_DISCOVERED, EVENT_EPISODE_DISCOVERED, EVENT_INDEX_UPDATED]
    for event in events:
        kind, episode = parse_index_event(json.dumps(event), topic=TOPIC_BY_EVENT_TYPE[event['event_type']])
        assert episode in ('existing-indexed', 'existing-untranscribed')
        assert kind == event['event_type']
        assert set(event['payload']) == {'episode_id'}


def test_existing_topics_do_not_issue_an_empty_create_request():
    class Admin:
        def list_topics(self, timeout):
            return SimpleNamespace(topics={'a': {}, 'b': {}})
        def create_topics(self, topics):
            raise AssertionError('existing topics must not be recreated')
    ensure_topics(Admin(), ['a', 'b'])
