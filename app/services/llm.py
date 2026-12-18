"""模型配置与连通性测试。

统一使用 AgentScope 的 OpenAI 兼容模型适配器，DeepSeek / 通义 / Moonshot /
智谱 / Ollama / 自定义端点均可复用同一套配置。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from .. import db
from ..config import LLM_PRESETS


@dataclass
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    temperature: float = 0.2
    max_tokens: int = 2048

    @property
    def configured(self) -> bool:
        if self.provider == "ollama":
            return bool(self.model and self.base_url)
        return bool(self.api_key and self.model and self.base_url)

    @property
    def label(self) -> str:
        return LLM_PRESETS.get(self.provider, {}).get("label", self.provider)


def load_config() -> LLMConfig:
    values = db.get_settings()
    provider = values.get("llm.provider", "deepseek")
    preset = LLM_PRESETS.get(provider, LLM_PRESETS["deepseek"])
    return LLMConfig(
        provider=provider,
        base_url=values.get("llm.base_url") or preset["base_url"],
        model=values.get("llm.model") or preset["model"],
        api_key=values.get("llm.api_key", ""),
        temperature=float(values.get("llm.temperature") or 0.2),
        max_tokens=int(values.get("llm.max_tokens") or 2048),
    )


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * len(key)
    return f"{key[:4]}{'•' * 8}{key[-4:]}"


def public_config() -> dict[str, Any]:
    config = load_config()
    return {
        "provider": config.provider,
        "provider_label": config.label,
        "base_url": config.base_url,
        "model": config.model,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "api_key_masked": mask_key(config.api_key),
        "configured": config.configured,
        "presets": [
            {"id": key, **value} for key, value in LLM_PRESETS.items()
        ],
    }


def build_model(config: LLMConfig | None = None):
    """构造 AgentScope 模型；未配置时返回 None（调用方切换离线模式）。"""

    config = config or load_config()
    if not config.configured:
        return None
    from agentscope.credential import OpenAICredential
    from agentscope.model import OpenAIChatModel

    credential = OpenAICredential(
        api_key=config.api_key or "ollama",
        base_url=config.base_url,
    )
    parameters = OpenAIChatModel.Parameters(
        temperature=config.temperature,
        max_tokens=config.max_tokens,
    )
    return OpenAIChatModel(
        credential=credential,
        model=config.model,
        parameters=parameters,
        stream=True,
    )


async def test_connection() -> dict[str, Any]:
    config = load_config()
    if not config.configured:
        return {"ok": False, "message": "尚未配置模型：请填写 API Key / 模型名。"}
    started = time.perf_counter()
    url = config.base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {config.api_key or 'ollama'}"}
    payload = {
        "model": config.model,
        "messages": [{"role": "user", "content": "只回复：pong"}],
        "max_tokens": 8,
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(url, headers=headers, json=payload)
        latency = round((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            text = response.text[:300]
            return {
                "ok": False,
                "message": f"HTTP {response.status_code}：{text}",
                "latency_ms": latency,
            }
        data = response.json()
        content = (
            data.get("choices", [{}])[0].get("message", {}).get("content", "")
        )
        return {
            "ok": True,
            "message": f"连接成功：{content[:40] or 'pong'}",
            "latency_ms": latency,
            "model": config.model,
        }
    except Exception as exc:
        return {"ok": False, "message": f"连接失败：{exc}", "latency_ms": None}
