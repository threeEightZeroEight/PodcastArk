"""BGE-M3 Provider 隔离测试：设备解析、编码参数、错误边界，以及真实 CPU/GPU 路径。

真实路径测试在**依赖或模型不可用时明确 skip**（不伪装通过）；无 CUDA 时 GPU 测试 skip。
"""
from __future__ import annotations

import sys
import types

import pytest

from services.worker import bge_embedder as be
from services.worker.analyzers import AnalyzerError


def _cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001
        return False


# ---- 设备解析（纯逻辑，注入假 torch） ----

def test_resolve_device_auto_prefers_cuda(monkeypatch):
    fake = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True))
    monkeypatch.setitem(sys.modules, "torch", fake)
    assert be.resolve_device("auto") == "cuda"


def test_resolve_device_falls_back_to_cpu(monkeypatch):
    fake = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))
    monkeypatch.setitem(sys.modules, "torch", fake)
    assert be.resolve_device("auto") == "cpu"
    assert be.resolve_device("cuda") == "cpu"
    assert be.resolve_device("cpu") == "cpu"


def test_resolve_device_explicit_cpu_without_torch(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)  # 模拟 torch 缺失
    assert be.resolve_device("cpu") == "cpu"


# ---- 编码行为（注入假 sentence-transformers） ----

class _FakeEncoder:
    def __init__(self, dim=1024):
        self._dim = dim
        self.max_seq_length = None
        self.calls = []

    def get_sentence_embedding_dimension(self):
        return self._dim

    def encode(self, texts, batch_size=None, normalize_embeddings=None, convert_to_numpy=None, show_progress_bar=None):
        self.calls.append(
            {"texts": list(texts), "batch_size": batch_size, "normalize_embeddings": normalize_embeddings}
        )
        return [[1.0] + [0.0] * (self._dim - 1) for _ in texts]


def _install_fake_st(monkeypatch, encoder):
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = lambda *a, **k: encoder
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    return module


def test_lazy_load_does_not_touch_model(monkeypatch):
    provider = be.BgeM3EmbeddingProvider(device="cpu")
    assert provider.loaded is False and provider._encoder is None


def test_embed_uses_normalization_and_batch(monkeypatch):
    encoder = _FakeEncoder()
    _install_fake_st(monkeypatch, encoder)
    provider = be.BgeM3EmbeddingProvider(device="cpu", batch_size=7)
    vectors = provider.embed(["a", "b"])
    assert len(vectors) == 2 and len(vectors[0]) == 1024
    assert encoder.calls[0]["normalize_embeddings"] is True
    assert encoder.calls[0]["batch_size"] == 7


def test_embed_queries_shares_path(monkeypatch):
    encoder = _FakeEncoder()
    _install_fake_st(monkeypatch, encoder)
    provider = be.BgeM3EmbeddingProvider(device="cpu")
    provider.embed_queries(["q"])
    assert len(encoder.calls) == 1 and encoder.calls[0]["texts"] == ["q"]


def test_dimension_mismatch_raises(monkeypatch):
    _install_fake_st(monkeypatch, _FakeEncoder(dim=512))
    provider = be.BgeM3EmbeddingProvider(device="cpu", dim=1024)
    with pytest.raises(AnalyzerError):
        provider.embed(["x"])


def test_missing_dependency_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    provider = be.BgeM3EmbeddingProvider(device="cpu")
    with pytest.raises(AnalyzerError):
        provider.embed(["x"])


# ---- 真实路径（依赖/模型缺失即 skip，不伪装通过） ----

def _real_provider(device: str):
    from pathlib import Path

    from services.worker.bge_embedder import BgeM3EmbeddingProvider

    if not Path("data/models/embeddings").exists():
        pytest.skip("模型缓存 data/models/embeddings 不存在")
    try:
        provider = BgeM3EmbeddingProvider(device=device)
        provider.embed(["warmup"])
    except AnalyzerError as exc:
        pytest.skip(f"BGE-M3 不可用：{type(exc).__name__}")
    return provider


def test_real_cpu_path():
    provider = _real_provider("cpu")
    assert provider.device == "cpu"
    vectors = provider.embed(["hello world"])
    assert len(vectors[0]) == 1024
    norm = sum(float(v) * float(v) for v in vectors[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-3


@pytest.mark.skipif(not _cuda_available(), reason="无 CUDA：GPU 路径不适用（明确跳过）")
def test_real_gpu_path():
    provider = _real_provider("cuda")
    assert provider.device == "cuda"
    vectors = provider.embed(["hello world"])
    assert len(vectors[0]) == 1024