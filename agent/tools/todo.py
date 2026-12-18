"""todo 工具：待办管理，数据存放在会话级 TodoStore 中实现隔离。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .base import Tool, ToolContext, ToolResult

MAX_TODO_TEXT_CHARS = 200


@dataclass
class TodoItem:
    id: int
    text: str
    done: bool = False
    created_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "done": self.done, "created_at": self.created_at}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TodoItem":
        return cls(
            id=int(data["id"]),
            text=str(data["text"]),
            done=bool(data.get("done", False)),
            created_at=str(data.get("created_at", "")),
        )


class TodoStore:
    """单个会话的待办集合，id 自增且会话内唯一。"""

    def __init__(self, items: list[TodoItem] | None = None) -> None:
        self._items: list[TodoItem] = sorted(items or [], key=lambda item: item.id)
        self._next_id = max((item.id for item in self._items), default=0) + 1

    @property
    def items(self) -> list[TodoItem]:
        return list(self._items)

    def add(self, text: str) -> TodoItem:
        item = TodoItem(id=self._next_id, text=text)
        self._next_id += 1
        self._items.append(item)
        return item

    def find(self, todo_id: int) -> TodoItem:
        for item in self._items:
            if item.id == todo_id:
                return item
        raise KeyError(f"待办 #{todo_id} 不存在")

    def complete(self, todo_id: int) -> TodoItem:
        item = self.find(todo_id)
        item.done = True
        return item

    def delete(self, todo_id: int) -> TodoItem:
        item = self.find(todo_id)
        self._items.remove(item)
        return item

    def render(self) -> str:
        """渲染为可注入 system prompt / 工具结果的文本。"""
        if not self._items:
            return "（暂无待办）"
        return "\n".join(f"#{item.id} [{'x' if item.done else ' '}] {item.text}" for item in self._items)

    def to_dicts(self) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self._items]

    @classmethod
    def from_dicts(cls, data: list[dict[str, Any]]) -> "TodoStore":
        return cls([TodoItem.from_dict(item) for item in data])


def _parse_todo_id(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("参数 todo_id 必须是整数")
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError("参数 todo_id 必须是整数") from exc


def _todo_handler(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    action = arguments.get("action")
    store = context.todos

    if action == "add":
        text = arguments.get("text")
        if not isinstance(text, str) or not text.strip():
            return ToolResult(False, "action=add 时参数 text 必须是非空字符串")
        text = text.strip()
        if len(text) > MAX_TODO_TEXT_CHARS:
            return ToolResult(False, f"待办内容过长（上限 {MAX_TODO_TEXT_CHARS} 字符）")
        item = store.add(text)
        return ToolResult(True, f"已添加待办 #{item.id}：{item.text}\n当前待办：\n{store.render()}")

    if action == "list":
        return ToolResult(True, f"当前待办（共 {len(store.items)} 条）：\n{store.render()}")

    if action in {"complete", "delete"}:
        try:
            todo_id = _parse_todo_id(arguments.get("todo_id"))
        except ValueError as exc:
            return ToolResult(False, f"action={action} 时{exc}")
        try:
            item = store.complete(todo_id) if action == "complete" else store.delete(todo_id)
        except KeyError as exc:
            return ToolResult(False, exc.args[0])
        done_word = "已完成" if action == "complete" else "已删除"
        return ToolResult(True, f"{done_word}待办 #{item.id}：{item.text}\n当前待办：\n{store.render()}")

    return ToolResult(False, "参数 action 只能是 add / list / complete / delete")


def build_todo_tool() -> Tool:
    return Tool(
        name="todo",
        description="管理当前会话的待办事项，支持新增、列出、完成、删除。",
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "list", "complete", "delete"],
                    "description": "操作类型",
                },
                "text": {"type": "string", "description": "待办内容，action=add 时必填"},
                "todo_id": {"type": "integer", "description": "待办编号，action=complete/delete 时必填"},
            },
            "required": ["action"],
        },
        handler=_todo_handler,
    )
