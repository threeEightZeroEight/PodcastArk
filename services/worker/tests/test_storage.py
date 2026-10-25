"""AudioStore / LocalFilesystemAudioStore 测试（离线）。"""
from pathlib import Path

import pytest

from services.worker.storage import (
    LocalFilesystemAudioStore,
    MultipleAudioCandidatesError,
    audio_key,
)


def test_audio_key_convention():
    assert audio_key("pod1", "ep1", ".mp3") == "audio/pod1/ep1/original.mp3"
    assert audio_key("pod1", "ep1", "mp3") == "audio/pod1/ep1/original.mp3"


def test_save_exists_delete(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    key = audio_key("pod", "ep1", ".mp3")
    ref = store.save(key, [b"abc", b"de"])
    assert ref.key == key and ref.size_bytes == 5
    assert store.exists(key)
    assert Path(store.path_for(key)) == tmp_path / key
    store.delete(key)
    assert not store.exists(key)


def test_save_atomic_overwrite_and_no_temp_left(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    key = audio_key("pod", "ep1", ".mp3")
    store.save(key, [b"12345"])
    store.save(key, [b"1234567890"])  # 覆盖
    assert (tmp_path / key).read_bytes() == b"1234567890"
    assert not any(".part" in p.name for p in tmp_path.rglob("*"))


def test_save_cleans_temp_on_failure(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    key = audio_key("pod", "ep1", ".mp3")

    def bad_chunks():
        yield b"ok"
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        store.save(key, bad_chunks())
    assert not (tmp_path / key).exists()
    assert not any(".part" in p.name for p in tmp_path.rglob("*"))

def test_resolve_zero_one_multiple(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    assert store.resolve("pod", "ep1") is None  # 0 候选
    store.save(audio_key("pod", "ep1", ".mp3"), [b"abc"])
    assert store.resolve("pod", "ep1").endswith("original.mp3")  # 1 候选
    store.save(audio_key("pod", "ep1", ".wav"), [b"x"])
    with pytest.raises(MultipleAudioCandidatesError):  # 多候选 → 明确报错
        store.resolve("pod", "ep1")


def test_resolve_ignores_temp_files(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    store.save(audio_key("pod", "ep1", ".mp3"), [b"abc"])
    (tmp_path / "audio/pod/ep1/original.mp3.part-deadbeef").write_bytes(b"tmp")
    # `.part-` 被排除；仅 1 个有效候选 → 不报多候选
    assert store.resolve("pod", "ep1").endswith("original.mp3")