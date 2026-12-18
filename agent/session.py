"""会话模型：隔离不同窗口的对话历史、待办与摘要。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .tools.todo import TodoStore


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class Session:
    """一个独立会话；窗口 1 / 窗口 2 分别对应不同实例。"""

    id: str
    messages: list[dict] = field(default_factory=list)
    todos: TodoStore = field(default_factory=TodoStore)
    summary: str = ""
    turn_id: int = 0
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def append(self, role: str, content: str, kind: str = "message") -> None:
        """追加一条对话记录；kind 用于压缩时区分消息类型。"""
        self.messages.append({"role": role, "content": content, "kind": kind})
        self.updated_at = _now()

    def begin_turn(self) -> int:
        """用户发起新一轮输入时调用，返回本轮序号。"""
        self.turn_id += 1
        self.updated_at = _now()
        return self.turn_id
