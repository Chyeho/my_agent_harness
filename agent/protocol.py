"""输出协议：system prompt 组装与模型输出的解析/校验。

不使用 OpenAI 原生 function calling，工具 Schema 以文本形式注入 system prompt，
模型按下方 JSON 协议返回，解析失败时抛出 ParseError 供上层重试。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

SYSTEM_PROMPT_TEMPLATE = """你是一个最小可用的命令行 Agent，通过调用工具来完成用户任务。

## 可用工具
{tools}

## 输出协议
每次回复只输出一个 JSON 对象，且不要在 JSON 前后输出任何解释文字：
1. 需要调用工具时：
{{"thought": "简短思考", "action": {{"type": "tool_call", "tool": "工具名", "arguments": {{"参数名": "值"}}}}}}
2. 可以直接回答时：
{{"thought": "简短思考", "action": {{"type": "final", "answer": "给用户的中文回复"}}}}

## 规则
- tool 必须是上面列出的工具名之一，arguments 必须是 JSON 对象且符合该工具的参数 Schema。
- 一次只调用一个工具；工具执行结果会以【工具执行结果】消息返回给你，可继续调用或直接 final。
- 待办类操作一律使用 todo 工具，不要凭空编造待办状态。
- 不要编造工具结果；工具失败时向用户说明原因，或尝试其他做法。
- 回答使用中文，简洁准确。
"""

FINAL_ANSWER_MAX_CHARS = 8000


@dataclass(frozen=True)
class ModelOutput:
    """一次解析成功的模型输出。"""

    thought: str
    action_type: str
    tool: str | None = None
    arguments: dict = field(default_factory=dict)
    answer: str | None = None
    raw: str = ""


class ParseError(Exception):
    """模型输出不符合协议。"""

    def __init__(self, reason: str, raw: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.raw = raw


def build_system_prompt(tools_text: str, memory_text: str = "", todo_text: str = "") -> str:
    """拼装 system prompt：角色 + 工具 Schema + 输出协议 + 记忆/待办。"""
    prompt = SYSTEM_PROMPT_TEMPLATE.replace("{tools}", tools_text.strip())
    if memory_text.strip():
        prompt += f"\n## 历史对话摘要\n{memory_text.strip()}\n"
    if todo_text.strip():
        prompt += f"\n## 当前待办\n{todo_text.strip()}\n"
    return prompt


def extract_json_objects(text: str) -> list[str]:
    """扫描文本中所有括号配平的 JSON 对象片段，忽略字符串内的括号。"""
    candidates: list[str] = []
    depth = 0
    start = -1
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            if depth > 0:
                in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                candidates.append(text[start : index + 1])
                start = -1
    return candidates


def parse_model_output(text: str, allowed_tools: set[str]) -> ModelOutput:
    """提取并校验模型输出；确保只有一个候选能通过校验。"""
    raw = (text or "").strip()
    if not raw:
        raise ParseError("模型返回为空", raw)

    candidates = extract_json_objects(raw)
    if not candidates:
        raise ParseError("未找到 JSON 对象，请严格按协议只输出一个 JSON 对象", raw)

    problems: list[str] = []
    parsed: list[ModelOutput] = []
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError as exc:
            problems.append(f"JSON 解析失败：{exc.msg}")
            continue
        try:
            parsed.append(_validate(payload, raw, allowed_tools))
        except ParseError as exc:
            problems.append(exc.reason)

    if len(parsed) == 1:
        return parsed[0]
    if len(parsed) > 1:
        raise ParseError("输出了多个 JSON 动作对象，请只输出一个", raw)
    # 去重后回传首个明确原因，便于模型纠正
    unique = list(dict.fromkeys(problems))
    raise ParseError("；".join(unique) or "输出不符合协议", raw)


def _validate(payload: object, raw: str, allowed_tools: set[str]) -> ModelOutput:
    """按协议逐字段校验，失败抛出带原因的 ParseError。"""
    if not isinstance(payload, dict):
        raise ParseError("顶层必须是 JSON 对象", raw)

    thought = payload.get("thought", "")
    if thought is None:
        thought = ""
    if not isinstance(thought, str):
        raise ParseError("thought 必须是字符串", raw)

    action = payload.get("action")
    if not isinstance(action, dict):
        raise ParseError('缺少 action 对象，应为 {"action": {"type": "tool_call" | "final"}}', raw)

    action_type = action.get("type")
    if action_type == "tool_call":
        tool = action.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            raise ParseError("tool_call 缺少 tool 字段", raw)
        tool = tool.strip()
        if tool not in allowed_tools:
            available = "、".join(sorted(allowed_tools))
            raise ParseError(f"未知工具 {tool}，可用工具：{available}", raw)
        arguments = action.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ParseError("arguments 必须是 JSON 对象", raw)
        return ModelOutput(thought=thought, action_type="tool_call", tool=tool, arguments=arguments, raw=raw)

    if action_type == "final":
        answer = action.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise ParseError("final 需要非空的 answer 字符串", raw)
        return ModelOutput(
            thought=thought,
            action_type="final",
            answer=answer.strip()[:FINAL_ANSWER_MAX_CHARS],
            raw=raw,
        )

    raise ParseError("action.type 只能是 tool_call 或 final", raw)


def render_assistant_action(output: ModelOutput) -> str:
    """把解析后的动作还原成规范 JSON，写回对话历史供模型参考。"""
    action: dict = {"type": output.action_type}
    if output.action_type == "tool_call":
        action["tool"] = output.tool
        action["arguments"] = output.arguments
    else:
        action["answer"] = output.answer
    return json.dumps({"thought": output.thought, "action": action}, ensure_ascii=False)


def clean_plain_text(text: str) -> str:
    """兜底：从一次失败的回复中提取可读文本（去掉空块与多余空行）。"""
    stripped = (text or "").strip().strip("`").strip()
    return stripped[:FINAL_ANSWER_MAX_CHARS]
