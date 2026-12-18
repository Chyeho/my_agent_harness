"""calculator 工具测试：正常计算与 AST 白名单的安全性。"""

from __future__ import annotations

import inspect

import pytest

from agent.tools import calculator as calculator_module
from agent.tools.base import ToolContext
from agent.tools.calculator import build_calculator_tool
from agent.tools.todo import TodoStore


@pytest.fixture
def handler():
    return build_calculator_tool().handler


@pytest.fixture
def context() -> ToolContext:
    return ToolContext(session_id="calc", todos=TodoStore())


def run(handler, context, expression):
    return handler({"expression": expression}, context)


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("1+2*3", "1+2*3 = 7"),
        ("(1+2)*3", "(1+2)*3 = 9"),
        ("2**10", "2**10 = 1024"),
        ("7//2", "7//2 = 3"),
        ("7%4", "7%4 = 3"),
        ("-3+1", "-3+1 = -2"),
        ("10/4", "10/4 = 2.5"),
    ],
)
def test_basic_arithmetic(handler, context, expression, expected):
    result = run(handler, context, expression)
    assert result.ok is True
    assert result.content == expected


def test_float_integer_result_is_normalized(handler, context):
    assert run(handler, context, "8/2").content.endswith("= 4")


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo hi')",
        "x + 1",
        "'a' * 3",
        "True + 1",
        "[1, 2][0]",
        "lambda: 1",
    ],
)
def test_rejects_non_whitelisted_syntax(handler, context, expression):
    result = run(handler, context, expression)
    assert result.ok is False
    assert "无法计算" in result.content


def test_zero_division(handler, context):
    result = run(handler, context, "1/0")
    assert result.ok is False
    assert "除数不能为 0" in result.content


def test_exponent_guard(handler, context):
    result = run(handler, context, "9**999")
    assert result.ok is False
    assert "指数" in result.content


def test_expression_too_long(handler, context):
    result = run(handler, context, "1+" * 150 + "1")
    assert result.ok is False
    assert "表达式过长" in result.content


@pytest.mark.parametrize("arguments", [{}, {"expression": ""}, {"expression": 123}, {"expression": None}])
def test_invalid_arguments(handler, context, arguments):
    result = handler(arguments, context)
    assert result.ok is False
    assert "expression" in result.content


def test_syntax_error(handler, context):
    result = run(handler, context, "1+*2")
    assert result.ok is False
    assert "语法错误" in result.content


def test_no_eval_in_source():
    """源码中不应出现 eval( 调用，确保安全性来自 AST 白名单。"""
    assert "eval(" not in inspect.getsource(calculator_module)
