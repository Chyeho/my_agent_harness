"""Runtime 测试：多轮工具、异常回灌、解析重试/兜底、轮次上限、追问与 trace。"""

from __future__ import annotations

import json
from dataclasses import replace

from agent.llm import LLMError
from agent.runtime import AgentRuntime
from agent.session import Session
from agent.tools.base import build_default_registry
from agent.trace import Tracer
from conftest import FakeLLM, final, tool_call


def make_runtime(settings, replies, tracer=None):
    llm = FakeLLM(replies)
    return AgentRuntime(settings, llm, build_default_registry(), tracer), llm


def test_chain_tools_then_final(settings):
    runtime, _ = make_runtime(
        settings,
        [tool_call("weather", city="上海"), tool_call("calculator", expression="1+1"), final("上海多云，1+1=2")],
    )
    session = Session(id="chain")
    result = runtime.run_turn(session, "查上海天气并算 1+1")

    assert result.stop_reason == "final"
    assert result.tool_rounds == 2
    assert [item["kind"] for item in session.messages] == [
        "user",
        "action",
        "tool_result",
        "action",
        "tool_result",
        "final",
    ]


def test_empty_input(settings):
    runtime, llm = make_runtime(settings, [])
    session = Session(id="empty")
    result = runtime.run_turn(session, "   ")
    assert result.stop_reason == "empty"
    assert session.messages == []
    assert llm.calls == []


def test_tool_error_fed_back_to_model(settings):
    runtime, llm = make_runtime(settings, [tool_call("calculator", expression="x+1"), final("表达式不合法")])
    result = runtime.run_turn(Session(id="err"), "算 x+1")

    assert result.stop_reason == "final"
    tool_message = llm.calls[1][-1]["content"]
    assert "状态=失败" in tool_message
    assert "无法计算" in tool_message


def test_max_tool_rounds_limit(settings):
    limited = replace(settings, max_tool_rounds=1)
    runtime, llm = make_runtime(limited, [tool_call("weather", city="上海"), tool_call("weather", city="北京")])
    result = runtime.run_turn(Session(id="limit"), "查两个城市")

    assert result.stop_reason == "limit"
    assert result.tool_rounds == 1
    assert "上限" in result.answer
    assert len(llm.calls) == 2
    assert result.answer == "本轮工具调用已达上限（1 次），我先停下来。可以把问题拆小一些，或告诉我下一步怎么做。"


def test_parse_retry_then_success(settings):
    runtime, llm = make_runtime(settings, ["我先查一下天气。", final("重试成功")])
    result = runtime.run_turn(Session(id="retry"), "查天气")

    assert result.stop_reason == "final"
    assert result.answer == "重试成功"
    assert len(llm.calls) == 2
    assert "协议错误" in llm.calls[1][-1]["content"]


def test_parse_fallback_after_retries(settings):
    runtime, llm = make_runtime(settings, ["第一次", "第二次", "第三次"])
    session = Session(id="fallback")
    result = runtime.run_turn(session, "你好")

    assert result.stop_reason == "parse_fallback"
    assert result.answer == "第三次"
    assert len(llm.calls) == 3
    assert session.messages[-1]["kind"] == "fallback"


def test_llm_error_returns_friendly_message(settings):
    runtime, _ = make_runtime(settings, [LLMError("网络超时")])
    session = Session(id="llmerr")
    result = runtime.run_turn(session, "你好")

    assert result.stop_reason == "error"
    assert "模型调用失败" in result.answer
    assert "网络超时" in result.answer
    assert session.messages[-1]["kind"] == "user"


def test_todo_persisted_and_injected_next_turn(settings):
    runtime, llm = make_runtime(
        settings,
        [tool_call("todo", action="add", text="带伞"), final("已记待办"), final("你记了带伞")],
    )
    session = Session(id="todo")
    runtime.run_turn(session, "记一下：出门带伞")
    runtime.run_turn(session, "我刚记了什么")

    assert "带伞" in session.todos.render()
    system_prompt = llm.calls[2][0]["content"]
    assert "当前待办" in system_prompt
    assert "带伞" in system_prompt


def test_followup_reuses_tool_context(settings):
    runtime, llm = make_runtime(
        settings,
        [tool_call("weather", city="上海"), final("上海多云"), tool_call("weather", city="北京"), final("北京晴")],
    )
    session = Session(id="followup")
    runtime.run_turn(session, "上海天气怎么样")
    result = runtime.run_turn(session, "那北京呢")

    assert result.answer == "北京晴"
    followup_messages = llm.calls[2]
    assert any("上海" in item["content"] for item in followup_messages)
    assert any("北京" in item["content"] for item in followup_messages)


def test_compression_runs_inside_runtime(settings, tmp_path):
    session = Session(id="compress")
    for index in range(12):
        session.append("user", f"第{index}轮目标", kind="user")
        session.append("assistant", f"第{index}轮回复", kind="final")

    compressed = replace(settings, max_messages=8, recent_messages=4)
    tracer = Tracer("compress", log_dir=tmp_path, echo=False)
    runtime, _ = make_runtime(compressed, [final("继续")], tracer)
    runtime.run_turn(session, "继续聊")

    assert "第0轮目标" in session.summary
    assert session.messages[0]["kind"] == "user"
    events = [json.loads(line)["event"] for line in tracer.path.read_text(encoding="utf-8").splitlines()]
    assert "context_compressed" in events


def test_compose_counts_system_prompt_tokens(settings, monkeypatch):
    """压缩判断必须把 system prompt 的 token 一起计入预算。"""
    import agent.runtime as runtime_module

    recorded = {}

    def fake_compress(session, settings_, extra_tokens=0):
        recorded["extra_tokens"] = extra_tokens
        return False

    monkeypatch.setattr(runtime_module, "compress_session", fake_compress)
    runtime, _ = make_runtime(settings, [final("好")])
    runtime.run_turn(Session(id="prompt"), "你好")

    assert recorded["extra_tokens"] > 0


def test_trace_records_tool_events(settings, tmp_path):
    tracer = Tracer("trace1", log_dir=tmp_path, echo=False)
    runtime, _ = make_runtime(settings, [tool_call("weather", city="上海"), final("好")], tracer)
    runtime.run_turn(Session(id="trace1"), "查天气")

    records = [json.loads(line) for line in tracer.path.read_text(encoding="utf-8").splitlines()]
    events = [record["event"] for record in records]
    assert events[0] == "turn_start"
    assert "tool_call" in events
    assert "tool_result" in events
    assert events[-1] == "turn_end"

    tool_result = next(record for record in records if record["event"] == "tool_result")
    assert tool_result["ok"] is True
    assert tool_result["session"] == "trace1"
    assert tool_result["duration_ms"] >= 0
