"""输出协议测试：JSON 提取、字段校验与 system prompt 组装。"""

from __future__ import annotations

import json

import pytest

from agent.protocol import (
    ParseError,
    build_system_prompt,
    clean_plain_text,
    extract_json_objects,
    parse_model_output,
)

ALLOWED = {"weather", "search"}


def tool_json(tool: str, arguments: dict) -> str:
    return json.dumps({"thought": "t", "action": {"type": "tool_call", "tool": tool, "arguments": arguments}}, ensure_ascii=False)


def final_json(answer: str) -> str:
    return json.dumps({"thought": "t", "action": {"type": "final", "answer": answer}}, ensure_ascii=False)


def test_parse_plain_tool_call():
    output = parse_model_output(tool_json("weather", {"city": "上海"}), ALLOWED)
    assert output.action_type == "tool_call"
    assert output.tool == "weather"
    assert output.arguments == {"city": "上海"}


def test_parse_final():
    output = parse_model_output(final_json("你好"), ALLOWED)
    assert output.action_type == "final"
    assert output.answer == "你好"


def test_parse_tolerates_code_fence_and_prose():
    text = f"好的，我来查一下：\n```json\n{tool_json('weather', {'city': '北京'})}\n```\n以上。"
    output = parse_model_output(text, ALLOWED)
    assert output.tool == "weather"


def test_parse_nested_braces_inside_string():
    text = tool_json("search", {"query": "花括号 {a: 1} 与 {b}"})
    output = parse_model_output(text, ALLOWED)
    assert output.arguments["query"] == "花括号 {a: 1} 与 {b}"


def test_parse_null_arguments_become_empty_dict():
    text = json.dumps({"thought": "t", "action": {"type": "tool_call", "tool": "search", "arguments": None}})
    output = parse_model_output(text, ALLOWED)
    assert output.arguments == {}


def test_extract_ignores_braces_in_strings():
    candidates = extract_json_objects('说明 {"a": "x}y"} 结束')
    assert candidates == ['{"a": "x}y"}']


def test_unknown_tool_reports_available_tools():
    with pytest.raises(ParseError) as excinfo:
        parse_model_output(tool_json("calendar", {}), ALLOWED)
    assert "未知工具" in excinfo.value.reason
    assert "weather" in excinfo.value.reason


@pytest.mark.parametrize(
    "payload, keyword",
    [
        ({"thought": "t"}, "action"),
        ({"action": {"type": "unknown"}}, "action.type"),
        ({"action": {"type": "tool_call", "arguments": {}}}, "tool"),
        ({"action": {"type": "tool_call", "tool": "weather", "arguments": []}}, "arguments"),
        ({"action": {"type": "final"}}, "answer"),
        ({"action": {"type": "final", "answer": "  "}}, "answer"),
        ({"thought": 1, "action": {"type": "final", "answer": "x"}}, "thought"),
    ],
)
def test_invalid_payloads(payload, keyword):
    with pytest.raises(ParseError) as excinfo:
        parse_model_output(json.dumps(payload, ensure_ascii=False), ALLOWED)
    assert keyword in excinfo.value.reason


def test_no_json_found():
    with pytest.raises(ParseError) as excinfo:
        parse_model_output("我觉得应该先查天气。", ALLOWED)
    assert "未找到 JSON" in excinfo.value.reason


def test_empty_reply():
    with pytest.raises(ParseError) as excinfo:
        parse_model_output("   ", ALLOWED)
    assert "为空" in excinfo.value.reason


def test_multiple_actions_rejected():
    text = final_json("一") + "\n" + final_json("二")
    with pytest.raises(ParseError) as excinfo:
        parse_model_output(text, ALLOWED)
    assert "多个" in excinfo.value.reason


def test_first_candidate_invalid_second_valid():
    text = '{"foo": 1} ' + final_json("兜底成功")
    output = parse_model_output(text, ALLOWED)
    assert output.answer == "兜底成功"


def test_build_system_prompt_contains_sections():
    prompt = build_system_prompt("### weather", memory_text="用户想查天气", todo_text="#1 [ ] 带伞")
    assert "### weather" in prompt
    assert "历史对话摘要" in prompt
    assert "用户想查天气" in prompt
    assert "当前待办" in prompt
    assert "带伞" in prompt


def test_build_system_prompt_omits_empty_sections():
    prompt = build_system_prompt("### weather")
    assert "历史对话摘要" not in prompt
    assert "当前待办" not in prompt


def test_clean_plain_text():
    assert clean_plain_text("```\n纯文本回答\n```") == "纯文本回答"
