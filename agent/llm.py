"""LLM 客户端：仅做一次 chat 封装，便于测试时替换成假实现。"""

from __future__ import annotations

import time
from typing import Protocol

from openai import OpenAI

from .config import Settings


class LLMError(Exception):
    """LLM 调用最终失败（已重试）。"""


class ChatModel(Protocol):
    """运行时依赖的最小接口，测试可注入假实现。"""

    def chat(self, messages: list[dict]) -> str: ...


class OpenAIClient:
    """OpenAI 兼容接口客户端。"""

    def __init__(self, settings: Settings, timeout: float = 60.0, max_retries: int = 2) -> None:
        self._client = OpenAI(api_key=settings.api_key, base_url=settings.base_url, timeout=timeout)
        self._model = settings.model
        self._max_retries = max_retries

    def chat(self, messages: list[dict]) -> str:
        """发送消息并返回纯文本；异常只带类型名，避免泄露请求细节。"""
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.2,
                )
                content = response.choices[0].message.content
                return (content or "").strip()
            except Exception as exc:  # noqa: BLE001 - 网络类异常统一重试
                last_error = exc
                if attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
        raise LLMError(f"LLM 调用失败（已重试 {self._max_retries} 次）：{type(last_error).__name__}")
