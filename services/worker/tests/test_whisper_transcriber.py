"""faster-whisper 真实转写实现单元测试（离线：注入 fake 模型，**不加载真实权重、不联网**）。"""
from types import SimpleNamespace

import pytest

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.processors import EpisodeSnapshot, ProcessorContext
from services.worker.storage import LocalFilesystemAudioStore, audio_key
from services.worker.transcribe_processor import TranscribeProcessor
from services.worker.transcriber import TranscriberError, TranscriptResult
from services.worker.whisper_transcriber import TranscriberInitError, WhisperTranscriber


class _FakeModel:
    """模拟 faster_whisper.WhisperModel：返回 (segments_iter, info)。"""

    def __init__(self, segments, language="zh", raises=None):
        self._segments = segments
        self._language = language
        self._raises = raises

    def transcribe(self, audio_path, language=None):
        if self._raises is not None:
            raise self._raises
        info = SimpleNamespace(language=self._language)
        return iter(self._segments), info


def _seg(start, end, text):
    return SimpleNamespace(start=start, end=end, text=text)


def _make(segments, language="zh", raises=None):
    model = _FakeModel(segments, language, raises)
    return WhisperTranscriber(model_factory=lambda name, **kwargs: model)


def test_maps_segment_seconds_to_ms_language_and_duration():
    transcriber = _make([_seg(0.0, 1.5, " hello "), _seg(1.5, 3.25, "world")], language="zh")
    result = transcriber.transcribe("/tmp/a.mp3")
    assert isinstance(result, TranscriptResult)
    assert [(s.start_ms, s.end_ms, s.text) for s in result.segments] == [
        (0, 1500, "hello"),
        (1500, 3250, "world"),
    ]
    assert result.segments[0].asr_confidence is None  # 不填造置信度
    assert result.language == "zh"
    assert result.transcribe_ms >= 0


def test_language_from_info_priority_and_fallback_to_argument():
    transcriber = _make([_seg(0.0, 1.0, "x")], language="zh")
    assert transcriber.transcribe("/tmp/a.mp3", language="en").language == "zh"  # info.language 优先

    class _ModelNoInfoLang(_FakeModel):
        def transcribe(self, audio_path, language=None):
            return iter([_seg(0.0, 1.0, "x")]), SimpleNamespace(language=None)

    t2 = WhisperTranscriber(model_factory=lambda name, **kwargs: _ModelNoInfoLang([]))
    assert t2.transcribe("/tmp/a.mp3", language="en").language == "en"  # 回退入参


def test_empty_output_returns_empty_segments():
    assert _make([]).transcribe("/tmp/a.mp3").segments == []


def test_runtime_engine_error_is_retryable_transcriber_error():
    transcriber = _make([], raises=RuntimeError("decode failed"))
    with pytest.raises(TranscriberError):
        transcriber.transcribe("/tmp/a.mp3")


def test_init_failure_raises_transcriber_init_error():
    def _boom(name, **kwargs):
        raise RuntimeError("model download failed")

    with pytest.raises(TranscriberInitError):
        WhisperTranscriber(model_factory=_boom)


def test_construction_initializes_model_eagerly():
    called = {"n": 0}

    def _factory(name, **kwargs):
        called["n"] += 1
        return _FakeModel([_seg(0.0, 1.0, "x")])

    WhisperTranscriber(model_factory=_factory)
    assert called["n"] == 1  # 启用即构造即加载（启动阶段初始化）


def test_transcribe_processor_maps_whisper_output_to_transcribed(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    store.save(audio_key("pod", "ep1", ".mp3"), [b"audio"])
    episode = EpisodeSnapshot(
        id="ep1", podcast_id="pod", guid="g1", audio_url="https://x/a.mp3",
        status=EpisodeStatus.TRANSCRIBING, title="t",
        allowed_for_processing=True, license_status="unknown",
    )
    context = ProcessorContext(job_id="j1", job_type=JobType.TRANSCRIBE, episode=episode)

    result = TranscribeProcessor(store, _make([_seg(0.0, 1.0, "hi")])).run(context)

    assert result.next_episode_status == EpisodeStatus.TRANSCRIBED
    assert result.transcript is not None and len(result.transcript.segments) == 1
    assert result.transcript.segments[0].text == "hi"