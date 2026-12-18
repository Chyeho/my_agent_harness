"""Context 组装：把会话历史转换成 LLM 消息列表。"""

from __future__ import annotations

from .session import Session


def build_messages(session: Session, system_prompt: str) -> list[dict]:
    """system prompt + 会话历史，历史只保留 role/content 两个字段。"""
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": item["role"], "content": item["content"]} for item in session.messages)
    return messages
