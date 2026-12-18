"""search / weather 工具测试：mock 数据与参数校验。"""

from __future__ import annotations

import pytest

from agent.tools.base import ToolContext
from agent.tools.search import build_search_tool
from agent.tools.todo import TodoStore
from agent.tools.weather import build_weather_tool


@pytest.fixture
def context() -> ToolContext:
    return ToolContext(session_id="mock", todos=TodoStore())


def test_search_returns_mock_results(context):
    result = build_search_tool().handler({"query": "agent runtime"}, context)
    assert result.ok is True
    assert "agent runtime" in result.content
    assert "mock" in result.content
    assert result.content.count("\n") >= 3


def test_search_top_k_limits_items(context):
    result = build_search_tool().handler({"query": "q", "top_k": 1}, context)
    assert result.ok is True
    assert result.content.count("1. ") == 1
    assert "2. " not in result.content


@pytest.mark.parametrize("top_k", [0, 6, "3", True])
def test_search_invalid_top_k(context, top_k):
    result = build_search_tool().handler({"query": "q", "top_k": top_k}, context)
    assert result.ok is False
    assert "top_k" in result.content


def test_search_missing_query(context):
    result = build_search_tool().handler({}, context)
    assert result.ok is False
    assert "query" in result.content


def test_weather_known_city(context):
    result = build_weather_tool().handler({"city": "上海"}, context)
    assert result.ok is True
    assert "上海" in result.content
    assert "mock" in result.content


def test_weather_unknown_city(context):
    result = build_weather_tool().handler({"city": "亚特兰蒂斯"}, context)
    assert result.ok is True
    assert "暂无该城市数据" in result.content


@pytest.mark.parametrize("arguments", [{}, {"city": "  "}, {"city": 1}])
def test_weather_invalid_city(context, arguments):
    result = build_weather_tool().handler(arguments, context)
    assert result.ok is False
    assert "city" in result.content
