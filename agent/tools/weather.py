"""weather 工具：按城市返回固定 mock 天气。"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult

_MOCK_WEATHER = {
    "北京": "晴，18~27℃，西北风 2 级，湿度 40%",
    "上海": "多云，21~28℃，东南风 3 级，湿度 65%",
    "深圳": "阵雨，25~31℃，南风 2 级，湿度 80%",
    "广州": "雷阵雨，26~32℃，南风 2 级，湿度 82%",
    "杭州": "阴，20~26℃，东风 2 级，湿度 70%",
}


def _weather_handler(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    city = arguments.get("city")
    if not isinstance(city, str) or not city.strip():
        return ToolResult(False, "参数 city 必须是非空字符串")
    city = city.strip()
    report = _MOCK_WEATHER.get(city, "暂无该城市数据，参考值：多云，20~27℃，微风，湿度 60%")
    return ToolResult(True, f"{city} 天气：{report}\n（mock 数据，非实时天气）")


def build_weather_tool() -> Tool:
    return Tool(
        name="weather",
        description="查询指定城市的天气，返回固定 mock 数据（非实时）。",
        parameters={
            "type": "object",
            "properties": {"city": {"type": "string", "description": "城市名，例如 北京"}},
            "required": ["city"],
        },
        handler=_weather_handler,
    )
