"""Agent 主循环：用户输入 → 模型决策 → 工具执行 → 结果回灌 → 终结。

一轮用户输入内循环执行工具，受 Settings.max_tool_rounds 限制；
模型输出解析失败时把错误原因回灌重试，重试耗尽后走纯文本兜底。
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .context import build_messages, compress_session
from .llm import ChatModel, LLMError
from .protocol import (
    ModelOutput,
    ParseError,
    build_system_prompt,
    clean_plain_text,
    parse_model_output,
    render_assistant_action,
)
from .session import Session
from .tools.base import ToolContext, ToolRegistry, render_result_message

MAX_PARSE_RETRIES = 2


class _ParseGiveUp(Exception):
    """解析重试耗尽，携带最后一次原始输出。"""

    def __init__(self, raw: str, reason: str) -> None:
        super().__init__(reason)
        self.raw = raw
        self.reason = reason


@dataclass(frozen=True)
class TurnResult:
    """一轮交互的结果与终止原因。"""

    answer: str
    tool_rounds: int
    stop_reason: str  # final / limit / parse_fallback / error


class AgentRuntime:
    """最小 Agent 运行时。"""

    def __init__(self, settings: Settings, llm: ChatModel, registry: ToolRegistry) -> None:
        self._settings = settings
        self._llm = llm
        self._registry = registry

    def run_turn(self, session: Session, user_input: str) -> TurnResult:
        """执行一轮完整交互，返回最终答复。"""
        text = (user_input or "").strip()
        if not text:
            return TurnResult("请输入内容。", 0, "empty")

        session.append("user", text, kind="user")
        session.begin_turn()
        context = ToolContext(session_id=session.id, todos=session.todos)
        tool_rounds = 0

        while True:
            try:
                output = self._decide(session)
            except LLMError as exc:
                answer = f"模型调用失败，请稍后重试（{exc}）。"
                return TurnResult(answer, tool_rounds, "error")
            except _ParseGiveUp as exc:
                # 兜底：解析彻底失败时把可读文本直接返回，避免用户拿不到任何回复
                answer = clean_plain_text(exc.raw) or "抱歉，本次回复格式异常，我无法处理，请换个说法再试。"
                session.append("assistant", answer, kind="fallback")
                return TurnResult(answer, tool_rounds, "parse_fallback")

            if output.action_type == "final":
                answer = output.answer or ""
                session.append("assistant", answer, kind="final")
                return TurnResult(answer, tool_rounds, "final")

            if tool_rounds >= self._settings.max_tool_rounds:
                answer = (
                    f"本轮工具调用已达上限（{self._settings.max_tool_rounds} 次），我先停下来。"
                    "可以把问题拆小一些，或告诉我下一步怎么做。"
                )
                session.append("assistant", answer, kind="limit")
                return TurnResult(answer, tool_rounds, "limit")

            session.append("assistant", render_assistant_action(output), kind="action")
            result = self._registry.execute(output.tool or "", output.arguments, context)
            tool_rounds += 1
            session.append("user", render_result_message(output.tool or "", result), kind="tool_result")

    def _decide(self, session: Session) -> ModelOutput:
        """请求模型并按协议解析；解析失败回灌错误原因重试。"""
        messages = self._compose(session)
        reply = self._llm.chat(messages)
        reason = ""
        for attempt in range(MAX_PARSE_RETRIES + 1):
            try:
                return parse_model_output(reply, self._registry.names)
            except ParseError as exc:
                reason = exc.reason
                if attempt == MAX_PARSE_RETRIES:
                    break
                messages = [
                    *messages,
                    {"role": "assistant", "content": reply},
                    {
                        "role": "user",
                        "content": f"【协议错误】{exc.reason}。请严格按照输出协议，只返回一个 JSON 对象，不要输出其他内容。",
                    },
                ]
                reply = self._llm.chat(messages)
        raise _ParseGiveUp(reply, reason)

    def _compose(self, session: Session) -> list[dict]:
        # 每轮决策前检查是否需要压缩，压缩结果写回会话并在本轮生效
        compress_session(session, self._settings)
        system_prompt = build_system_prompt(
            self._registry.to_prompt(),
            memory_text=session.summary,
            todo_text=session.todos.render(),
        )
        return build_messages(session, system_prompt)
