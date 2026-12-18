"""calculator 工具：AST 白名单求值，禁止 eval / exec。"""

from __future__ import annotations

import ast
import math
import operator
from typing import Any

from .base import Tool, ToolContext, ToolResult

MAX_EXPRESSION_CHARS = 200
MAX_EXPONENT = 100  # 防止 9 ** 9 ** 9 之类的指数爆炸

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_node(node: ast.AST) -> int | float:
    """递归求值，仅允许数字常量、四则运算、取模、整除、幂与正负号。"""
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("只支持数字常量")
        return value
    if isinstance(node, ast.BinOp):
        op = _BINARY_OPS.get(type(node.op))
        if op is None:
            raise ValueError(f"不支持的运算符：{type(node.op).__name__}")
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"指数绝对值不能超过 {MAX_EXPONENT}")
        return op(left, right)
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise ValueError(f"不支持的一元运算符：{type(node.op).__name__}")
        return op(_eval_node(node.operand))
    raise ValueError(f"不支持的语法：{type(node).__name__}")


def _format_number(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        raise ValueError("计算结果不是有限数值")
    if value.is_integer():
        return str(int(value))
    return repr(value)


def _calculator_handler(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    expression = arguments.get("expression")
    if not isinstance(expression, str) or not expression.strip():
        return ToolResult(False, "参数 expression 必须是非空字符串")
    expression = expression.strip()
    if len(expression) > MAX_EXPRESSION_CHARS:
        return ToolResult(False, f"表达式过长（上限 {MAX_EXPRESSION_CHARS} 字符）")

    try:
        tree = ast.parse(expression, mode="eval")
        value = _eval_node(tree)
        formatted = _format_number(value)
    except SyntaxError:
        return ToolResult(False, f"表达式语法错误：{expression}")
    except ZeroDivisionError:
        return ToolResult(False, "除数不能为 0")
    except (ValueError, OverflowError) as exc:
        return ToolResult(False, f"无法计算：{exc}")
    except RecursionError:
        return ToolResult(False, "表达式嵌套过深")

    return ToolResult(True, f"{expression} = {formatted}")


def build_calculator_tool() -> Tool:
    return Tool(
        name="calculator",
        description="计算数学表达式，支持 + - * / // % ** 与括号，仅接受数字常量。",
        parameters={
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "待计算的表达式，例如 (1+2)*3 或 2**10",
                }
            },
            "required": ["expression"],
        },
        handler=_calculator_handler,
    )
