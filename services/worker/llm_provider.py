"""OpenAI 兼容 LLM Provider（DeepSeek / OpenAI / qwen 等；规格 §12）。

配置来源：`LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`（见 `.env.example`）。
仅使用项目既有依赖 `httpx`，**不新增依赖**。

能力边界（如实）：
- **未配置 key** → `config_from_env` 返回 `None`，调用方按规格**降级**（不伪造答案）。
- 已配置但请求失败 → 抛 `LLMError`，调用方据此降级或报错，**不伪造**。

注意：早期 DeepSeek 控制台粘贴的 `key = sk-...` **不是**标准变量名，需在 `.env` 中规范为
`LLM_API_KEY` 等（本模块只读标准变量）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List, Optional

import httpx

# provider → (默认 base_url, 默认 model)
_PROVIDER_DEFAULTS: Dict[str, tuple[str, str]] = {
    "deepseek": ("https://api.deepseek.com", "deepseek-chat"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
}


class LLMConfigError(ValueError):
    """LLM 配置缺失或非法。"""


class LLMError(RuntimeError):
    """LLM 调用失败。"""


@dataclass(frozen=True, slots=True)
class LLMConfig:
    provider: str
    base_url: str
    api_key: str
    model: str
    timeout: float = 60.0

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "LLMConfig":
        source = env if env is not None else os.environ
        provider = (source.get("LLM_PROVIDER") or "").strip().lower()
        api_key = (source.get("LLM_API_KEY") or "").strip()
        if not api_key:
            raise LLMConfigError("LLM_API_KEY 未配置")
        default_base, default_model = _PROVIDER_DEFAULTS.get(provider, ("", ""))
        base_url = (source.get("LLM_BASE_URL") or "").strip() or default_base
        model = (source.get("LLM_MODEL") or "").strip() or default_model
        if not base_url:
            raise LLMConfigError(f"无法确定 {provider or 'provider'} 的 base_url（请设 LLM_BASE_URL）")
        if not model:
            raise LLMConfigError(f"无法确定 {provider or 'provider'} 的 model（请设 LLM_MODEL）")
        return cls(
            provider=provider or "openai",
            base_url=base_url.rstrip("/"),
            api_key=api_key,
            model=model,
        )


def config_from_env(env: Optional[Dict[str, str]] = None) -> Optional[LLMConfig]:
    """有完整配置返回 `LLMConfig`；否则 `None`（调用方降级）。"""
    try:
        return LLMConfig.from_env(env)
    except LLMConfigError:
        return None


class OpenAICompatibleLLM:
    """OpenAI 兼容的 `/chat/completions` 客户端。"""

    def __init__(self, config: LLMConfig):
        self._config = config

    @property
    def model(self) -> str:
        return self._config.model

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> str:
        url = f"{self._config.base_url}/chat/completions"
        try:
            resp = httpx.post(
                url,
                headers={"Authorization": f"Bearer {self._config.api_key}"},
                json={
                    "model": self._config.model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=self._config.timeout,
            )
        except httpx.HTTPError as exc:  # 网络/超时
            raise LLMError(f"LLM 请求失败：{type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise LLMError(f"LLM 返回 HTTP {resp.status_code}")
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("LLM 响应结构异常") from exc
        if not isinstance(content, str):
            raise LLMError("LLM 响应 content 非字符串")
        return content


def provider_from_env(env: Optional[Dict[str, str]] = None) -> Optional[OpenAICompatibleLLM]:
    config = config_from_env(env)
    return OpenAICompatibleLLM(config) if config is not None else None