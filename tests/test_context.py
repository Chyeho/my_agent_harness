"""Context 测试：token 估算、压缩触发条件与压缩后的关键信息保留。"""

from __future__ import annotations

import json
from dataclasses import replace

from agent.context import (
    DIGEST_ITEM_CHARS,
    SUMMARY_MAX_CHARS,
    _truncate,
    build_messages,
    compress_session,
    estimate_messages_tokens,
    estimate_tokens,
    merge_into_summary,
    parse_summary,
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
    assert len(session.summary) <= SUMMARY_MAX_CHARS


def test_should_compress_counts_extra_tokens(settings):
    session = Session(id="extra")
    session.append("user", "中" * 10, kind="user")
    budget = replace(settings, token_budget=100, max_messages=1000)

    assert should_compress(session, budget) is False
    assert should_compress(session, budget, extra_tokens=200) is True


def test_truncate_prefers_sentence_boundary():
    text = "这是第一句比较长的话，用来测试边界截断行为。" + "后续内容" * 30
    truncated = _truncate(text, 50)

    assert truncated.endswith("。…")
    assert len(truncated) <= 51


def test_truncate_keeps_short_text():
    assert _truncate("短句", DIGEST_ITEM_CHARS) == "短句"


def test_summary_lines_are_complete(settings):
    session = Session(id="lines")
    for index in range(30):
        session.append("user", f"第{index}轮目标：整理需求并输出结论", kind="user")
        session.append("assistant", f"已处理第{index}轮", kind="final")

    assert compress_session(session, replace(settings, max_messages=8, recent_messages=4)) is True

    for line in session.summary.splitlines():
        assert line.startswith(("【", "- ")), line
        assert len(line) <= DIGEST_ITEM_CHARS + 8, line

    sections = parse_summary(session.summary)
    assert sections.goals and sections.conclusions
    # 重新渲染不应改变已完整成行的条目
    assert parse_summary(merge_into_summary(session.summary, [])).goals == sections.goals


def test_first_goal_survives_200_rounds(settings):
    session = Session(id="long-term")
    tight = replace(settings, max_messages=10, recent_messages=4)

    for index in range(200):
        session.append("user", f"第{index}轮目标：完成编号 {index} 的任务", kind="user")
        session.append("assistant", f"第{index}轮已完成", kind="final")
        compress_session(session, tight)

    assert "【用户目标】" in session.summary
    assert "第0轮目标" in session.summary
    assert len(session.summary) <= SUMMARY_MAX_CHARS
    assert session.messages[0]["kind"] == "user"
    for line in session.summary.splitlines():
        assert line.startswith(("【", "- ")), line


def test_legacy_summary_is_migrated(settings):
    session = Session(id="legacy")
    session.summary = (
        "- 用户：整理周报\n"
        "- 助手：已给出周报大纲\n"
        '- 调用工具 todo，参数 {"action": "add"}'
    )
    for index in range(10):
        session.append("user", f"新目标{index}", kind="user")
        session.append("assistant", f"新结论{index}", kind="final")

    assert compress_session(session, replace(settings, max_messages=6, recent_messages=4)) is True

    assert "【用户目标】" in session.summary
    assert "整理周报" in session.summary
    assert "【关键结论】" in session.summary
    assert "周报大纲" in session.summary
    assert "【完成记录】" in session.summary
    assert "调用工具 todo" in session.summary


def test_parse_summary_sectioned_roundtrip():
    sections = parse_summary("【用户目标】\n- 目标A\n【关键结论】\n- 结论B\n【完成记录】\n- 调用工具 search")

    assert sections.goals == ["目标A"]
    assert sections.conclusions == ["结论B"]
    assert sections.progress == ["调用工具 search"]


def test_parse_summary_keeps_unknown_legacy_lines():
    sections = parse_summary("一段没有前缀的历史摘要")
    assert sections.progress == ["一段没有前缀的历史摘要"]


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
