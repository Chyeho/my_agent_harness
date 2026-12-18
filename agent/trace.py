"""执行 trace：JSONL 落盘 + 控制台简要日志，所有字段统一脱敏。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import PROJECT_ROOT

LOG_DIR = PROJECT_ROOT / "logs"
SENSITIVE_KEYS = {"api_key", "apikey", "authorization", "token", "secret", "password", "openai_api_key"}
_SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")
ECHO_EVENTS = {"tool_call", "tool_result", "context_compressed", "llm_error", "parse_error"}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def redact(value: Any) -> Any:
    """递归脱敏：敏感 key 的值替换为 ***，字符串中的 sk- 字面量一并屏蔽。"""
    if isinstance(value, dict):
        return {
            str(key): ("***" if str(key).lower() in SENSITIVE_KEYS else redact(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _SECRET_PATTERN.sub("***", value)
    return value


def _preview(value: Any, limit: int = 120) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


class Tracer:
    """按会话记录 trace；写盘失败不影响主流程。"""

    def __init__(self, session_id: str, log_dir: Path | None = None, echo: bool = True) -> None:
        self.session_id = session_id
        self.path = Path(log_dir or LOG_DIR) / f"trace-{session_id}.jsonl"
        self._echo = echo

    def log(self, event: str, **fields: Any) -> None:
        record = redact({"ts": _now(), "session": self.session_id, "event": event, **fields})
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass  # trace 仅是观测手段，不能影响对话

        if self._echo and event in ECHO_EVENTS:
            detail = " ".join(f"{key}={_preview(value)}" for key, value in fields.items())
            print(f"[trace] {event} {detail}".rstrip())
