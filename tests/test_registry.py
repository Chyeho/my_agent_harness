"""工具注册表测试：注册、Schema 序列化与异常兜底。"""

from __future__ import annotations

import pytest

from agent.tools.base import (
    Tool,
    ToolContext,
    ToolRegistry,
    ToolResult,
    build_default_registry,
    render_result_message,
)
from agent.tools.todo import TodoStore


def make_tool(name: str = "echo", handler=None, parameters=None) -> Tool:
    return Tool(
        name=name,
        description="回声工具",
        parameters=parameters or {"type": "object", "properties": {"text": {"type": "string"}}},
        handler=handler or (lambda arguments, context: ToolResult(True, str(arguments.get("text", "")))),
    )


def context() -> ToolContext:
    return ToolContext(session_id="reg", todos=TodoStore())


def test_register_and_get():
    registry = ToolRegistry()
    registry.register(make_tool())
    assert registry.names == {"echo"}
    assert registry.get("echo").name == "echo"


def test_duplicate_registration_rejected():
    registry = ToolRegistry()
    registry.register(make_tool())
    with pytest.raises(ValueError):
        registry.register(make_tool())


def test_to_prompt_contains_name_description_schema():
    registry = ToolRegistry()
    registry.register(make_tool())
    prompt = registry.to_prompt()
    assert "### echo" in prompt
    assert "回声工具" in prompt
    assert '"properties"' in prompt


def test_execute_unknown_tool_returns_failure():
    result = ToolRegistry().execute("nope", {}, context())
    assert result.ok is False
    assert "不存在" in result.content


def test_execute_catches_handler_exception():
    def boom(arguments, context):
        raise RuntimeError("磁盘炸了")

    registry = ToolRegistry()
    registry.register(make_tool(handler=boom))
    result = registry.execute("echo", {}, context())
    assert result.ok is False
    assert "RuntimeError" in result.content
    assert "磁盘炸了" in result.content


def test_execute_rejects_invalid_return_type():
    registry = ToolRegistry()
    registry.register(make_tool(handler=lambda arguments, context: "纯字符串"))
    result = registry.execute("echo", {}, context())
    assert result.ok is False
    assert "返回值类型非法" in result.content


def test_render_result_message_marks_status_and_truncates():
    message = render_result_message("echo", ToolResult(True, "x" * 3000))
    assert "状态=成功" in message
    assert "结果已截断" in message

    failed = render_result_message("echo", ToolResult(False, "坏了"))
    assert "状态=失败" in failed


def test_default_registry_has_four_tools():
    assert build_default_registry().names == {"calculator", "search", "weather", "todo"}
