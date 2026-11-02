"""LLM Provider 配置解析与调用边界的离线测试（不发起真实网络调用）。"""
from __future__ import annotations

import pytest

import services.worker.llm_provider as mod
from services.worker.llm_provider import (
    LLMConfig,
    LLMConfigError,
    LLMError,
    OpenAICompatibleLLM,
    config_from_env,
    provider_from_env,
)


def test_config_missing_key_raises():
    with pytest.raises(LLMConfigError):
        LLMConfig.from_env({})


def test_config_deepseek_defaults():
    cfg = LLMConfig.from_env({"LLM_PROVIDER": "deepseek", "LLM_API_KEY": "sk-x"})
    assert cfg.base_url == "https://api.deepseek.com"
    assert cfg.model == "deepseek-chat"


def test_config_openai_defaults():
    cfg = LLMConfig.from_env({"LLM_PROVIDER": "openai", "LLM_API_KEY": "sk-x"})
    assert cfg.base_url == "https://api.openai.com/v1"
    assert cfg.model == "gpt-4o-mini"


def test_config_overrides_and_trailing_slash():
    cfg = LLMConfig.from_env(
        {
            "LLM_PROVIDER": "deepseek",
            "LLM_API_KEY": "sk-x",
            "LLM_BASE_URL": "https://proxy.example/v1/",
            "LLM_MODEL": "deepseek-reasoner",
        }
    )
    assert cfg.base_url == "https://proxy.example/v1"
    assert cfg.model == "deepseek-reasoner"


def test_config_unknown_provider_requires_url_and_model():
    with pytest.raises(LLMConfigError):
        LLMConfig.from_env({"LLM_PROVIDER": "qwen", "LLM_API_KEY": "sk-x"})
    cfg = LLMConfig.from_env(
        {
            "LLM_PROVIDER": "qwen",
            "LLM_API_KEY": "sk-x",
            "LLM_BASE_URL": "https://dashscope.example/v1",
            "LLM_MODEL": "qwen-max",
        }
    )
    assert cfg.model == "qwen-max"


def test_config_from_env_none_when_missing():
    assert config_from_env({}) is None
    assert provider_from_env({}) is None


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


def test_chat_bad_status_raises(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda *a, **k: _Resp(401, {"error": "unauthorized"}))
    llm = OpenAICompatibleLLM(
        LLMConfig("deepseek", "https://api.deepseek.com", "sk-x", "deepseek-chat")
    )
    with pytest.raises(LLMError):
        llm.chat([{"role": "user", "content": "x"}])


def test_chat_malformed_body_raises(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda *a, **k: _Resp(200, {"choices": []}))
    llm = OpenAICompatibleLLM(
        LLMConfig("deepseek", "https://api.deepseek.com", "sk-x", "deepseek-chat")
    )
    with pytest.raises(LLMError):
        llm.chat([{"role": "user", "content": "x"}])


def test_chat_ok_parses_content(monkeypatch):
    monkeypatch.setattr(
        mod.httpx,
        "post",
        lambda *a, **k: _Resp(200, {"choices": [{"message": {"content": "ok"}}]}),
    )
    llm = OpenAICompatibleLLM(
        LLMConfig("deepseek", "https://api.deepseek.com", "sk-x", "deepseek-chat")
    )
    assert llm.chat([{"role": "user", "content": "x"}]) == "ok"