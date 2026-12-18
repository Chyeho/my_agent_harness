"""search 工具：返回固定 mock 数据，不发起真实网络请求。"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult

MAX_TOP_K = 5

_MOCK_RESULTS = (
    "Agent Runtime 由「接收输入 → 决策动作 → 执行工具 → 判断是否继续」四个步骤循环构成。",
    "工具注册表统一维护工具名称、描述与参数 Schema，Schema 会序列化进 system prompt。",
    "Session 用于隔离不同窗口的对话、待办与摘要，避免互相污染。",
)


def _search_handler(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    query = arguments.get("query")
    if not isinstance(query, str) or not query.strip():
        return ToolResult(False, "参数 query 必须是非空字符串")

    top_k = arguments.get("top_k", 3)
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= MAX_TOP_K:
        return ToolResult(False, f"参数 top_k 必须是 1~{MAX_TOP_K} 之间的整数")

    lines = [f"检索词：{query.strip()}", "（以下为 mock 数据，非真实检索结果）"]
    for index, item in enumerate(_MOCK_RESULTS[:top_k], start=1):
        lines.append(f"{index}. {item}")
    return ToolResult(True, "\n".join(lines))


def build_search_tool() -> Tool:
    return Tool(
        name="search",
        description="检索资料，返回固定 mock 结果（用于演示，不代表真实信息）。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词"},
                "top_k": {
                    "type": "integer",
                    "description": f"返回条数，1~{MAX_TOP_K}，默认 3",
                    "minimum": 1,
                    "maximum": MAX_TOP_K,
                },
            },
            "required": ["query"],
        },
        handler=_search_handler,
    )
