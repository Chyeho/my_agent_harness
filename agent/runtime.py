"""Agent 主循环：用户输入 → 模型决策 → 工具执行 → 结果回灌 → 终结。

一轮用户输入内循环执行工具，受 Settings.max_tool_rounds 限制；
模型输出解析失败时把错误原因回灌重试，重试耗尽后走纯文本兜底。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .config import Settings
from .context import build_messages, compress_session, estimate_messages_tokens, estimate_tokens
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
from .trace import Tracer

MAX_PARSE_RETRIES = 2
REPLY_PREVIEW_CHARS = 300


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

    def __init__(
        self,
        settings: Settings,
        llm: ChatModel,
        registry: ToolRegistry,
        tracer: Tracer | None = None,
    ) -> None:
        self._settings = settings
        self._llm = llm
        self._registry = registry
        self.tracer = tracer

    def run_turn(self, session: Session, user_input: str) -> TurnResult:
        """执行一轮完整交互，返回最终答复。"""
        text = (user_input or "").strip()
        if not text:
            return TurnResult("请输入内容。", 0, "empty")

        session.append("user", text, kind="user")
        session.begin_turn()
        self._log("turn_start", turn=session.turn_id, input=text)

        context = ToolContext(session_id=session.id, todos=session.todos)
        tool_rounds = 0

        while True:
            try:
                output = self._decide(session)
            except LLMError as exc:
                self._log("llm_error", error=type(exc).__name__)
                answer = f"模型调用失败，请稍后重试（{exc}）。"
                return self._finish(session, answer, tool_rounds, "error")
            except _ParseGiveUp as exc:
                self._log("parse_failed", reason=exc.reason, raw=exc.raw[:REPLY_PREVIEW_CHARS])
                # 兜底：解析彻底失败时把可读文本直接返回，避免用户拿不到任何回复
                answer = clean_plain_text(exc.raw) or "抱歉，本次回复格式异常，我无法处理，请换个说法再试。"
                session.append("assistant", answer, kind="fallback")
                return self._finish(session, answer, tool_rounds, "parse_fallback")

            if output.action_type == "final":
                answer = output.answer or ""
                session.append("assistant", answer, kind="final")
                return self._finish(session, answer, tool_rounds, "final")

            if tool_rounds >= self._settings.max_tool_rounds:
                answer = (
                    f"本轮工具调用已达上限（{self._settings.max_tool_rounds} 次），我先停下来。"
                    "可以把问题拆小一些，或告诉我下一步怎么做。"
                )
                self._log("tool_limit", limit=self._settings.max_tool_rounds)
                session.append("assistant", answer, kind="limit")
                return self._finish(session, answer, tool_rounds, "limit")

            tool_name = output.tool or ""
            self._log("tool_call", tool=tool_name, arguments=output.arguments)
            session.append("assistant", render_assistant_action(output), kind="action")

            started = time.perf_counter()
            result = self._registry.execute(tool_name, output.arguments, context)
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            tool_rounds += 1
            self._log(
                "tool_result",
                tool=tool_name,
                ok=result.ok,
                duration_ms=duration_ms,
                content=result.content,
            )
            session.append("user", render_result_message(tool_name, result), kind="tool_result")

    def _decide(self, session: Session) -> ModelOutput:
        """请求模型并按协议解析；解析失败回灌错误原因重试。"""
        messages = self._compose(session)
        reply = self._llm.chat(messages)
        self._log(
            "llm_call",
            messages=len(messages),
            prompt_tokens=estimate_messages_tokens(messages),
            reply=reply[:REPLY_PREVIEW_CHARS],
        )

        reason = ""
        for attempt in range(MAX_PARSE_RETRIES + 1):
            try:
                return parse_model_output(reply, self._registry.names)
            except ParseError as exc:
                reason = exc.reason
                self._log("parse_error", attempt=attempt + 1, reason=exc.reason)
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
        # system prompt 同样占用 token 预算，压缩判断需把它一起计入
        system_prompt = self._build_system_prompt(session)
        if compress_session(session, self._settings, extra_tokens=estimate_tokens(system_prompt)):
            # 摘要与消息都变了，重新生成 system prompt
            system_prompt = self._build_system_prompt(session)
            self._log(
                "context_compressed",
                messages=len(session.messages),
                summary_chars=len(session.summary),
                tokens=estimate_messages_tokens(session.messages) + estimate_tokens(system_prompt),
            )
        return build_messages(session, system_prompt)

    def _build_system_prompt(self, session: Session) -> str:
        return build_system_prompt(
            self._registry.to_prompt(),
            memory_text=session.summary,
            todo_text=session.todos.render(),
        )

    def _finish(self, session: Session, answer: str, tool_rounds: int, stop_reason: str) -> TurnResult:
        self._log("turn_end", stop_reason=stop_reason, tool_rounds=tool_rounds)
        return TurnResult(answer, tool_rounds, stop_reason)

    def _log(self, event: str, **fields) -> None:
        if self.tracer is not None:
            self.tracer.log(event, **fields)
