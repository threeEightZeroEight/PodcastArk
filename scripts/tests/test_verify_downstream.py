import httpx

from scripts.verify_downstream import validate_jump, verify
import pytest


@pytest.mark.parametrize('item', [
    {'episode_id': 'ep', 'start_ms': 5000, 'end_ms': 6000, 'jump_url': '/episode/other?t=5'},
    {'episode_id': 'ep', 'start_ms': 5000, 'end_ms': 6000, 'jump_url': '/episode/ep?t=50'},
    {'episode_id': 'ep', 'start_ms': -1, 'end_ms': 6000, 'jump_url': '/episode/ep?t=0'},
])
def test_invalid_source_links_fail(item):
    with pytest.raises(ValueError):
        validate_jump(item)


def test_network_and_api_failures_do_not_become_successful_zero_metrics():
    def respond(request):
        if request.url.path.endswith('_count'):
            count = 3 if request.method == 'GET' else 0
            return httpx.Response(200, json={'count': count})
        return httpx.Response(503, json={'detail': 'not ready'})
    with httpx.Client(base_url='http://api/', transport=httpx.MockTransport(respond)) as api, \
            httpx.Client(base_url='http://es/', transport=httpx.MockTransport(respond)) as es:
        report = verify(api, es)
    assert report['ok'] is False
    assert all(not check['ok'] for check in report['checks'])
    coverage = next(check for check in report['checks'] if check['name'] == 'index_vector_coverage')
    assert '0/3' in coverage['error']
