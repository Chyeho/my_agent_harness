"""Context 组装与压缩：估算 token、折叠历史消息、生成 LLM 消息列表。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .config import Settings
from .session import Session

MESSAGE_OVERHEAD_TOKENS = 4
SUMMARY_MAX_CHARS = 2000
DIGEST_ITEM_CHARS = 120
SECTION_MAX_CHARS = 600
RECENT_USER_GOALS = 5  # 用户目标段保留：首条目标 + 最近 5 条

GOAL_SECTION = "用户目标"
CONCLUSION_SECTION = "关键结论"
PROGRESS_SECTION = "完成记录"
_SECTION_FIELDS = {
    GOAL_SECTION: "goals",
    CONCLUSION_SECTION: "conclusions",
    PROGRESS_SECTION: "progress",
}
_SENTENCE_MARKS = ("。", "！", "？", "；", ". ", "! ", "? ", "; ", "，", ", ")


@dataclass
class SummarySections:
    """摘要的三个分段，每段都是「单行且已截断」的条目列表。"""

    goals: list[str] = field(default_factory=list)
    conclusions: list[str] = field(default_factory=list)
    progress: list[str] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    """粗略估算 token：中文按 1 字 1 token，其他字符按 4 字符 1 token。"""
    if not text:
        return 0
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    return cjk + (len(text) - cjk + 3) // 4


def estimate_messages_tokens(messages: list[dict]) -> int:
    return sum(estimate_tokens(str(item.get("content", ""))) + MESSAGE_OVERHEAD_TOKENS for item in messages)


def should_compress(session: Session, settings: Settings, extra_tokens: int = 0) -> bool:
    """消息条数或估算 token 超阈值时触发压缩。

    extra_tokens 用于把 system prompt 等固定开销一起计入预算，否则压缩会触发偏晚。
    """
    if len(session.messages) > settings.max_messages:
        return True
    return estimate_messages_tokens(session.messages) + extra_tokens > settings.token_budget


def compress_session(session: Session, settings: Settings, extra_tokens: int = 0) -> bool:
    """把较早的消息折叠进 summary，只保留最近若干条原文；返回是否发生压缩。

    待办由 system prompt 每轮结构化注入，不参与压缩；用户目标、关键结论与
    工具过程分别进入摘要的三个分段，首条用户目标始终保留。
    """
    if not should_compress(session, settings, extra_tokens) or len(session.messages) < 2:
        return False

    keep = min(settings.recent_messages, max(1, len(session.messages) // 2))
    # 压缩窗口必须从某个用户输入开始，避免模型丢失本轮目标或拿到孤立工具结果
    while keep < len(session.messages) and session.messages[-keep].get("kind") != "user":
        keep += 1

    older = session.messages[:-keep]
    if not older:
        return False

    session.summary = merge_into_summary(session.summary, older)
    session.messages = [dict(item) for item in session.messages[-keep:]]
    return True


def _truncate(text: str, limit: int = DIGEST_ITEM_CHARS) -> str:
    """在句末标点或空格边界截断并补省略号，避免从句子中间硬切。"""
    flattened = " ".join(str(text).split())
    if len(flattened) <= limit:
        return flattened

    window = flattened[:limit]
    threshold = max(1, limit // 3)
    for mark in _SENTENCE_MARKS:
        position = window.rfind(mark)
        if position >= threshold:
            return window[: position + len(mark)].rstrip() + "…"
    position = window.rfind(" ")
    if position >= threshold:
        return window[:position].rstrip() + "…"
    return window.rstrip() + "…"


def _describe_action(content: str) -> str:
    """把工具调用动作渲染成一行过程记录。"""
    try:
        payload = json.loads(content)
        action = payload.get("action") or {}
        if action.get("type") == "tool_call":
            arguments = json.dumps(action.get("arguments") or {}, ensure_ascii=False)
            return f"调用工具 {action.get('tool')}，参数 {arguments}"
    except (json.JSONDecodeError, TypeError, AttributeError):
        pass
    return content


def _classify_message(message: dict) -> tuple[str, str] | None:
    """按消息类型归类到摘要分段，返回 (字段名, 单行摘要)；空消息返回 None。

    归类规则（kind 与摘要行前缀一一对应）：
    - kind=user（用户输入）→ goals：用户的原始诉求，摘要行不带前缀；
    - kind=final / fallback / limit（助手最终回复）→ conclusions：本轮结论或兜底说明；
    - kind=action（工具调用 JSON）→ progress：渲染为「调用工具 X，参数 …」；
    - kind=tool_result（【工具执行结果】消息）→ progress：工具执行过程与结果；
    - 其他未知 kind → progress：整行保留，避免信息丢失。
    """
    kind = message.get("kind", "message")
    content = str(message.get("content", "")).strip()
    if not content:
        return None
    if kind == "user":
        return "goals", _truncate(content)
    if kind in {"final", "fallback", "limit"}:
        return "conclusions", _truncate(content)
    if kind == "action":
        return "progress", _truncate(_describe_action(content))
    return "progress", _truncate(content)


def _classify_legacy_line(line: str) -> tuple[str, str]:
    """归类旧版摘要的单行：按「用户：」「助手：」前缀映射，其余归入完成记录。"""
    if line.startswith("用户："):
        return "goals", _truncate(line[len("用户：") :])
    if line.startswith(("助手：", "助手回答：")):
        return "conclusions", _truncate(line.split("：", 1)[1])
    return "progress", _truncate(line)


def parse_summary(text: str) -> SummarySections:
    """解析已有摘要，兼容旧版无分段标题的纯文本摘要。

    旧格式是纯文本行（形如「- 用户：…」「- 助手：…」「- 调用工具 …」），
    按前缀归类；无法识别前缀的行整体保留在「完成记录」段，不做丢弃。
    """
    sections = SummarySections()
    if not text or not text.strip():
        return sections

    if not any(f"【{name}】" in text for name in _SECTION_FIELDS):
        for raw_line in text.splitlines():
            item = raw_line.strip().lstrip("-").strip()
            if item:
                target, line = _classify_legacy_line(item)
                getattr(sections, target).append(line)
        return sections

    current = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matched = next((name for name in _SECTION_FIELDS if line == f"【{name}】"), None)
        if matched:
            current = _SECTION_FIELDS[matched]
            continue
        if not current:
            continue
        item = line.lstrip("-").strip()
        if item:
            getattr(sections, current).append(_truncate(item))
    return sections


def _cap_lines(lines: list[str], max_chars: int, keep_first: bool = False) -> list[str]:
    """每行保持完整；超长时从最早的行开始整行丢弃，不切割半行。"""
    result = list(lines)
    first = result[0] if (keep_first and result) else None
    rest = result[1:] if keep_first else result

    total = sum(len(item) + 1 for item in result)
    while rest and total > max_chars:
        total -= len(rest.pop(0)) + 1

    return ([first] if first is not None else []) + rest


def _cap_goals(goals: list[str]) -> list[str]:
    """保留首条用户目标 + 最近 RECENT_USER_GOALS 条，保证首个目标永不被挤掉。"""
    capped = list(goals)
    if len(capped) > RECENT_USER_GOALS + 1:
        capped = capped[:1] + capped[-RECENT_USER_GOALS:]

    capped = _cap_lines(capped, SECTION_MAX_CHARS, keep_first=True)
    if capped and len(capped[0]) > SECTION_MAX_CHARS:
        capped[0] = _truncate(capped[0], SECTION_MAX_CHARS - 1)
    return capped


def _render_block(name: str, items: list[str]) -> str:
    return f"【{name}】\n" + "\n".join(f"- {item}" for item in items)


def render_summary(sections: SummarySections) -> str:
    """渲染三段摘要；每段有字符上限，整体超限时按行丢弃最早的非目标内容。"""
    goals = _cap_goals(sections.goals)
    conclusions = _cap_lines(sections.conclusions, SECTION_MAX_CHARS)
    progress = _cap_lines(sections.progress, SECTION_MAX_CHARS)

    def compose() -> str:
        blocks = [
            _render_block(name, items)
            for name, items in (
                (GOAL_SECTION, goals),
                (CONCLUSION_SECTION, conclusions),
                (PROGRESS_SECTION, progress),
            )
            if items
        ]
        return "\n".join(blocks)

    text = compose()
    while len(text) > SUMMARY_MAX_CHARS and progress:
        progress.pop(0)
        text = compose()
    while len(text) > SUMMARY_MAX_CHARS and conclusions:
        conclusions.pop(0)
        text = compose()
    return text


def merge_into_summary(existing: str, messages: list[dict]) -> str:
    """把待折叠的消息并入已有摘要（含旧格式兼容），返回新的摘要文本。"""
    sections = parse_summary(existing)
    for message in messages:
        classified = _classify_message(message)
        if classified is None:
            continue
        target, line = classified
        getattr(sections, target).append(line)
    return render_summary(sections)


def build_messages(session: Session, system_prompt: str) -> list[dict]:
    """system prompt + 会话历史，历史只保留 role/content 两个字段。"""
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": item["role"], "content": item["content"]} for item in session.messages)
    return messages
