"""Context 组装与压缩：估算 token、折叠历史消息、生成 LLM 消息列表。"""

from __future__ import annotations

import json

from .config import Settings
from .session import Session

MESSAGE_OVERHEAD_TOKENS = 4
SUMMARY_MAX_CHARS = 2000
DIGEST_ITEM_CHARS = 120


def estimate_tokens(text: str) -> int:
    """粗略估算 token：中文按 1 字 1 token，其他字符按 4 字符 1 token。"""
    if not text:
        return 0
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    return cjk + max(1, (len(text) - cjk) // 4)


def estimate_messages_tokens(messages: list[dict]) -> int:
    return sum(estimate_tokens(str(item.get("content", ""))) + MESSAGE_OVERHEAD_TOKENS for item in messages)


def should_compress(session: Session, settings: Settings) -> bool:
    """消息条数或估算 token 超过阈值时触发压缩。"""
    if len(session.messages) > settings.max_messages:
        return True
    return estimate_messages_tokens(session.messages) > settings.token_budget


def compress_session(session: Session, settings: Settings) -> bool:
    """把较早的消息折叠进 summary，只保留最近若干条原文；返回是否发生压缩。

    待办与用户目标：待办由 system prompt 每轮结构化注入，不受压缩影响；
    用户目标通过摘要中的「用户：…」条目保留。
    """
    if not should_compress(session, settings) or len(session.messages) < 2:
        return False

    keep = min(settings.recent_messages, max(1, len(session.messages) // 2))
    # 压缩窗口必须从某个用户输入开始，避免模型丢失本轮目标或拿到孤立工具结果
    while keep < len(session.messages) and session.messages[-keep].get("kind") != "user":
        keep += 1

    older = session.messages[:-keep]
    if not older:
        return False

    digest = _build_digest(older)
    if digest:
        session.summary = _merge_summary(session.summary, digest)
    session.messages = [dict(item) for item in session.messages[-keep:]]
    return True


def _describe_message(message: dict) -> str | None:
    kind = message.get("kind", "message")
    content = str(message.get("content", "")).strip().replace("\n", " ")
    if not content:
        return None
    if kind == "user":
        return f"用户：{content[:DIGEST_ITEM_CHARS]}"
    if kind == "tool_result":
        return content[:DIGEST_ITEM_CHARS]
    if kind == "action":
        return _describe_action(content)
    return f"助手：{content[:DIGEST_ITEM_CHARS]}"


def _describe_action(content: str) -> str:
    try:
        payload = json.loads(content)
        action = payload.get("action") or {}
        if action.get("type") == "tool_call":
            arguments = json.dumps(action.get("arguments") or {}, ensure_ascii=False)
            return f"调用工具 {action.get('tool')}，参数 {arguments[:80]}"
    except (json.JSONDecodeError, TypeError, AttributeError):
        pass
    return f"助手动作：{content[:DIGEST_ITEM_CHARS]}"


def _build_digest(messages: list[dict]) -> str:
    lines = [line for line in (_describe_message(item) for item in messages) if line]
    return "\n".join(f"- {line}" for line in lines)


def _merge_summary(existing: str, digest: str) -> str:
    """合并摘要，超长时保留最近的尾部内容。"""
    parts = [part.strip() for part in (existing, digest) if part and part.strip()]
    return "\n".join(parts)[-SUMMARY_MAX_CHARS:]


def build_messages(session: Session, system_prompt: str) -> list[dict]:
    """system prompt + 会话历史，历史只保留 role/content 两个字段。"""
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": item["role"], "content": item["content"]} for item in session.messages)
    return messages
