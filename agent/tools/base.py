"""工具定义、上下文与注册表。

工具由「名称 + 描述 + 参数 JSON Schema + handler」组成，注册表负责把 Schema
序列化后注入 system prompt，并统一捕获 handler 异常转换成结构化错误结果。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # 仅用于类型标注，避免运行期循环导入
    from .todo import TodoStore

TOOL_RESULT_PREVIEW_CHARS = 2000


@dataclass(frozen=True)
class ToolResult:
    """工具执行结果：ok=False 表示工具自身报告失败，而非进程异常。"""

    ok: bool
    content: str


@dataclass
class ToolContext:
    """工具执行上下文，承载会话级状态（如待办）。"""

    session_id: str
    todos: "TodoStore"


@dataclass(frozen=True)
class Tool:
    """一个可被 LLM 调用的工具。"""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], ToolResult]

    def render_spec(self) -> str:
        """渲染成注入 system prompt 的文本片段。"""
        schema = json.dumps(self.parameters, ensure_ascii=False, separators=(",", ":"))
        return f"### {self.name}\n描述：{self.description}\n参数 Schema：{schema}"


class ToolRegistry:
    """工具注册表：注册、查找、Schema 序列化、安全执行。"""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if not tool.name:
            raise ValueError("工具名不能为空")
        if tool.name in self._tools:
            raise ValueError(f"工具 {tool.name} 已注册")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise KeyError(f"未知工具：{name}")
        return self._tools[name]

    @property
    def names(self) -> set[str]:
        return set(self._tools)

    def to_prompt(self) -> str:
        """把全部工具渲染为 system prompt 中的工具清单。"""
        return "\n\n".join(tool.render_spec() for tool in self._tools.values())

    def execute(self, name: str, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        """执行工具；任何异常都转成失败结果回灌给模型，不向上抛出。"""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(False, f"工具 {name} 不存在，请从可用工具中选择")
        try:
            result = tool.handler(arguments, context)
        except Exception as exc:  # noqa: BLE001 - 工具异常必须回灌给模型
            return ToolResult(False, f"工具执行异常：{type(exc).__name__}: {exc}")
        if not isinstance(result, ToolResult):
            return ToolResult(False, f"工具 {name} 返回值类型非法")
        return result


def render_result_message(tool_name: str, result: ToolResult) -> str:
    """把工具结果渲染成可回灌给模型的消息文本。"""
    status = "成功" if result.ok else "失败"
    content = result.content.strip()
    if len(content) > TOOL_RESULT_PREVIEW_CHARS:
        content = content[:TOOL_RESULT_PREVIEW_CHARS] + "……（结果已截断）"
    return f"【工具执行结果】工具={tool_name} 状态={status}\n{content}"


def build_default_registry() -> ToolRegistry:
    """注册内置工具，返回可直接使用的注册表。"""
    from .calculator import build_calculator_tool
    from .search import build_search_tool
    from .todo import build_todo_tool
    from .weather import build_weather_tool

    registry = ToolRegistry()
    for builder in (build_calculator_tool, build_search_tool, build_weather_tool, build_todo_tool):
        registry.register(builder())
    return registry
