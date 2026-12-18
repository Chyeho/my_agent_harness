"""Trace 测试：脱敏、JSONL 落盘与写盘失败降级。"""

from __future__ import annotations

import json

from agent.trace import Tracer, redact


def test_redact_nested_sensitive_fields():
    cleaned = redact(
        {
            "api_key": "sk-abcdef123456",
            "nested": {"Authorization": "Bearer xyz"},
            "items": [{"token": "t"}],
            "text": "key=sk-abcdef123456",
            "normal": "保留",
        }
    )

    assert cleaned["api_key"] == "***"
    assert cleaned["nested"]["Authorization"] == "***"
    assert cleaned["items"][0]["token"] == "***"
    assert cleaned["text"] == "key=***"
    assert cleaned["normal"] == "保留"


def test_tracer_writes_redacted_jsonl(tmp_path):
    tracer = Tracer("s1", log_dir=tmp_path, echo=False)
    tracer.log("tool_call", tool="weather", arguments={"api_key": "sk-abcdef123456", "city": "上海"})

    content = (tmp_path / "trace-s1.jsonl").read_text(encoding="utf-8")
    record = json.loads(content)

    assert record["event"] == "tool_call"
    assert record["session"] == "s1"
    assert record["arguments"]["api_key"] == "***"
    assert record["arguments"]["city"] == "上海"
    assert "sk-abcdef123456" not in content


def test_tracer_appends_multiple_lines(tmp_path):
    tracer = Tracer("s2", log_dir=tmp_path, echo=False)
    tracer.log("first")
    tracer.log("second")

    lines = (tmp_path / "trace-s2.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["first", "second"]


def test_tracer_write_failure_is_swallowed(tmp_path):
    blocker = tmp_path / "logs"
    blocker.write_text("我是文件不是目录", encoding="utf-8")

    tracer = Tracer("s3", log_dir=blocker, echo=False)
    tracer.log("tool_call", tool="weather")  # 不应抛异常


def test_tracer_echo_only_selected_events(tmp_path, capsys):
    tracer = Tracer("s4", log_dir=tmp_path, echo=True)
    tracer.log("turn_start", turn=1)
    tracer.log("tool_call", tool="weather", arguments={"city": "上海"})

    output = capsys.readouterr().out
    assert "[trace] tool_call" in output
    assert "turn_start" not in output
