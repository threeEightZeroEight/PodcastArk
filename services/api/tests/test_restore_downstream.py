import subprocess
from types import SimpleNamespace

import pytest

from scripts import restore_downstream as restore


def test_restore_passes_raw_blob_bytes_as_stdin(tmp_path, monkeypatch):
    raw = b"-- MySQL dump\n_binary '\x00\xff\xbc'\r\n"
    (tmp_path / 'podcastark.sql').write_bytes(raw)
    monkeypatch.setattr(restore, 'check_handover', lambda _: {'errors': 0})
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        if 'stdin' in kwargs:
            assert kwargs['stdin'].read() == raw
            assert kwargs['stdin'].mode == 'rb'
        return SimpleNamespace(stdout=b'0\n')
    monkeypatch.setattr(subprocess, 'run', run)
    restore.restore(tmp_path, ['docker', 'compose'])
    assert len(calls) == 2
    assert '--binary-mode=1' in calls[1][-1]


def test_refuses_to_touch_an_existing_database(tmp_path, monkeypatch):
    monkeypatch.setattr(restore, 'check_handover', lambda _: {'errors': 0})
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=b'11\n')
    monkeypatch.setattr(subprocess, 'run', run)
    with pytest.raises(ValueError, match='拒绝覆盖'):
        restore.restore(tmp_path, ['docker'])
    assert len(calls) == 1


def test_bad_handover_never_contacts_docker(tmp_path, monkeypatch):
    monkeypatch.setattr(restore, 'check_handover', lambda _: {'errors': 1})
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('must not contact Docker'))
    with pytest.raises(ValueError, match='交接检查失败'):
        restore.restore(tmp_path, ['docker'])


def test_check_only_never_opens_the_dump(tmp_path, monkeypatch):
    monkeypatch.setattr(restore, 'check_handover', lambda _: {'errors': 0})
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout=b'0\n'))
    restore.restore(tmp_path, ['docker'], check_only=True)
