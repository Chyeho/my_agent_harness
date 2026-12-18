"""会话模型与持久化：隔离不同窗口的对话历史、待办与摘要。"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import PROJECT_ROOT
from .tools.todo import TodoStore

SESSION_DIR = PROJECT_ROOT / "sessions"
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MESSAGE_KINDS = {"user", "action", "tool_result", "final", "fallback", "limit", "message"}


class SessionError(Exception):
    """会话 id 非法或会话文件无法读取。"""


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "turn_id": self.turn_id,
            "summary": self.summary,
            "messages": self.messages,
            "todos": self.todos.to_dicts(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Session":
        if not isinstance(data, dict):
            raise SessionError("会话数据必须是 JSON 对象")
        session = cls(
            id=str(data["id"]),
            created_at=str(data.get("created_at", _now())),
            updated_at=str(data.get("updated_at", _now())),
            turn_id=int(data.get("turn_id", 0)),
            summary=str(data.get("summary", "")),
            todos=TodoStore.from_dicts(data.get("todos") or []),
        )
        for item in data.get("messages") or []:
            if not isinstance(item, dict) or "role" not in item or "content" not in item:
                continue
            kind = item.get("kind", "message")
            session.messages.append(
                {
                    "role": str(item["role"]),
                    "content": str(item["content"]),
                    "kind": kind if kind in MESSAGE_KINDS else "message",
                }
            )
        return session


class SessionStore:
    """session 落盘：每个会话一个 JSON 文件，写入采用临时文件 + 原子替换。"""

    def __init__(self, root: Path | None = None) -> None:
        self._root = Path(root or SESSION_DIR)

    def validate_id(self, session_id: str) -> str:
        session_id = (session_id or "").strip()
        if not SESSION_ID_PATTERN.fullmatch(session_id):
            raise SessionError("会话 id 只能包含字母、数字、下划线和短横线，长度 1~64")
        return session_id

    def path_for(self, session_id: str) -> Path:
        return self._root / f"{self.validate_id(session_id)}.json"

    def exists(self, session_id: str) -> bool:
        return self.path_for(session_id).exists()

    def load_or_create(self, session_id: str) -> tuple[Session, str | None]:
        """加载会话；文件损坏时备份并新建，返回 (会话, 警告信息)。"""
        session_id = self.validate_id(session_id)
        path = self.path_for(session_id)
        if not path.exists():
            return Session(id=session_id), None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            session = Session.from_dict(data)
            session.id = session_id
            return session, None
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, SessionError) as exc:
            backup = path.with_suffix(f".json.corrupt-{datetime.now().strftime('%Y%m%d%H%M%S')}")
            try:
                os.replace(path, backup)
                return Session(id=session_id), f"会话文件损坏（{type(exc).__name__}），已备份为 {backup.name} 并新建会话"
            except OSError:
                return Session(id=session_id), f"会话文件损坏（{type(exc).__name__}），已新建会话"

    def save(self, session: Session) -> Path:
        path = self.path_for(session.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(session.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
        return path

    def list_ids(self) -> list[str]:
        """按最近修改时间倒序列出已有会话 id。"""
        if not self._root.exists():
            return []
        files = sorted(self._root.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
        return [item.stem for item in files]
