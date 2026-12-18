"""测试公共工具：路径修正、假 LLM、协议构造器与临时会话目录。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.config import Settings  # noqa: E402
from agent.session import SessionStore  # noqa: E402


class FakeLLM:
    """按脚本顺序返回预设回复的假模型，同时记录每次收到的 messages。"""

    def __init__(self, replies: list) -> None:
        self._replies = list(replies)
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        if not self._replies:
            raise AssertionError("预设回复已用完")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def tool_call(tool: str, **arguments) -> str:
    payload = {"thought": "调用工具", "action": {"type": "tool_call", "tool": tool, "arguments": arguments}}
    return json.dumps(payload, ensure_ascii=False)


def final(answer: str) -> str:
    payload = {"thought": "完成", "action": {"type": "final", "answer": answer}}
    return json.dumps(payload, ensure_ascii=False)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        api_key="sk-test-key-123456",
        base_url="http://localhost/v1",
        model="fake-model",
        max_tool_rounds=5,
        token_budget=100000,
        max_messages=1000,
        recent_messages=12,
    )


@pytest.fixture
def store(tmp_path) -> SessionStore:
    return SessionStore(tmp_path / "sessions")
