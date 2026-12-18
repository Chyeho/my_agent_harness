"""Context 测试：token 估算、压缩触发条件与压缩后的关键信息保留。"""

from __future__ import annotations

import json
from dataclasses import replace

from agent.context import (
    build_messages,
    compress_session,
    estimate_messages_tokens,
    estimate_tokens,
    should_compress,
)
from agent.session import Session


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("你好世界") == 4
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("中" * 100) == 100


def test_should_compress_by_message_count(settings):
    session = Session(id="count")
    for _ in range(5):
        session.append("user", "hi", kind="user")
    assert should_compress(session, replace(settings, max_messages=4)) is True
    assert should_compress(session, replace(settings, max_messages=5)) is False


def test_should_compress_by_token_budget(settings):
    session = Session(id="tokens")
    session.append("user", "中" * 100, kind="user")
    assert should_compress(session, replace(settings, token_budget=50, max_messages=1000)) is True


def test_compress_keeps_goal_todos_and_recent_context(settings):
    session = Session(id="compress")
    session.todos.add("带伞")
    for index in range(10):
        session.append("user", f"目标{index}", kind="user")
        session.append("assistant", f"回复{index}", kind="final")
    session.append("user", "当前问题", kind="user")
    session.append(
        "assistant",
        json.dumps({"thought": "t", "action": {"type": "tool_call", "tool": "weather", "arguments": {"city": "上海"}}}),
        kind="action",
    )
    session.append("user", "【工具执行结果】工具=weather 状态=成功\n上海多云", kind="tool_result")

    compressed = replace(settings, max_messages=4, recent_messages=2)
    assert compress_session(session, compressed) is True

    assert "目标0" in session.summary
    assert session.todos.render() == "#1 [ ] 带伞"
    assert session.messages[0]["kind"] == "user"
    assert session.messages[0]["content"] == "当前问题"
    assert any(item["kind"] == "tool_result" for item in session.messages)


def test_compress_noop_below_threshold(settings):
    session = Session(id="small")
    session.append("user", "你好", kind="user")
    assert compress_session(session, settings) is False
    assert len(session.messages) == 1


def test_compress_noop_when_no_older_messages(settings):
    session = Session(id="noolder")
    session.append("user", "问", kind="user")
    session.append("assistant", "{}", kind="action")
    session.append("user", "工具结果", kind="tool_result")

    tight = replace(settings, max_messages=1, recent_messages=1)
    assert compress_session(session, tight) is False
    assert len(session.messages) == 3


def test_compress_summary_is_capped(settings):
    session = Session(id="cap")
    for index in range(200):
        session.append("user", f"第{index}轮：非常长的用户目标描述" + "细节" * 30, kind="user")
        session.append("assistant", "收到", kind="final")

    assert compress_session(session, replace(settings, max_messages=10, recent_messages=4)) is True
    assert len(session.summary) <= 2000


def test_build_messages_structure(settings):
    session = Session(id="build")
    session.append("user", "你好", kind="user")
    messages = build_messages(session, "system prompt")

    assert messages[0] == {"role": "system", "content": "system prompt"}
    assert messages[1] == {"role": "user", "content": "你好"}


def test_estimate_messages_tokens_includes_overhead(settings):
    session = Session(id="overhead")
    session.append("user", "", kind="user")
    messages = build_messages(session, "s")
    # 空内容也要计入每条消息的固定开销
    assert estimate_messages_tokens(messages) >= 8
