"""命令行入口：基于 REPL 的最小 Agent 交互，支持多会话切换与持久化。"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from agent.config import ConfigError, load_settings
from agent.llm import OpenAIClient
from agent.runtime import AgentRuntime
from agent.session import Session, SessionError, SessionStore
from agent.tools.base import build_default_registry
from agent.trace import Tracer

EXIT_COMMANDS = {"/exit", "/quit"}
HISTORY_DEFAULT_ITEMS = 10
HISTORY_PREVIEW_CHARS = 120
ROLE_LABELS = {"user": "用户", "assistant": "助手", "system": "系统"}
COMMAND_HINT = "命令：/new [id]  /switch <id>  /sessions  /history [n]  /exit"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="最小可用 Agent Harness")
    parser.add_argument("--session", default="default", help="会话 id，用于隔离不同窗口的状态")
    return parser


def _generate_session_id() -> str:
    return datetime.now().strftime("s%Y%m%d-%H%M%S")


def _save(store: SessionStore, session: Session) -> None:
    """保存会话；磁盘异常只提示，不中断 REPL。"""
    try:
        store.save(session)
    except OSError as exc:
        print(f"警告：会话保存失败（{type(exc).__name__}），本次改动可能未落盘")


def _print_history(session: Session, limit: int) -> None:
    print(f"会话 {session.id}：共 {len(session.messages)} 条记录，{session.turn_id} 轮")
    if session.summary:
        print("【历史摘要】")
        print(session.summary)
    print("【当前待办】")
    print(session.todos.render())
    recent = session.messages[-limit:]
    if recent:
        print("【最近记录】")
        for item in recent:
            role = ROLE_LABELS.get(item["role"], item["role"])
            content = item["content"].replace("\n", " ")
            print(f"- {role}：{content[:HISTORY_PREVIEW_CHARS]}")


def _print_sessions(store: SessionStore, current_id: str) -> None:
    session_ids = store.list_ids()
    if not session_ids:
        print("暂无已保存的会话")
        return
    for session_id in session_ids:
        suffix = "（当前）" if session_id == current_id else ""
        print(f"- {session_id}{suffix}")


def _handle_command(line: str, session: Session, store: SessionStore) -> Session:
    """处理 REPL 内命令，返回操作后的当前会话。"""
    parts = line.split()
    command = parts[0]

    if command == "/history":
        limit = HISTORY_DEFAULT_ITEMS
        if len(parts) > 1 and parts[1].isdigit():
            limit = max(1, int(parts[1]))
        _print_history(session, limit)
        return session

    if command == "/new":
        _save(store, session)
        if len(parts) > 1:
            new_id = store.validate_id(parts[1])
        else:
            new_id = _generate_session_id()
        if store.exists(new_id):
            print(f"会话 {new_id} 已存在，请使用 /switch {new_id} 切换")
            return session
        created, warning = store.load_or_create(new_id)
        if warning:
            print(f"提示：{warning}")
        _save(store, created)
        print(f"已新建会话：{new_id}")
        return created

    if command == "/switch":
        if len(parts) < 2:
            print("用法：/switch <session_id>")
            return session
        target_id = store.validate_id(parts[1])
        if target_id == session.id:
            print(f"已经在会话 {target_id}")
            return session
        existed = store.exists(target_id)
        _save(store, session)
        target, warning = store.load_or_create(target_id)
        if warning:
            print(f"提示：{warning}")
        state = "已切换到" if existed else "目标会话不存在，已新建"
        print(f"{state}：{target_id}")
        return target

    if command == "/sessions":
        _print_sessions(store, session.id)
        return session

    print(f"未知命令：{command}（{COMMAND_HINT}）")
    return session


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 1

    store = SessionStore()
    try:
        session, warning = store.load_or_create(args.session)
    except SessionError as exc:
        print(f"会话错误：{exc}", file=sys.stderr)
        return 1
    if warning:
        print(f"提示：{warning}")

    runtime = AgentRuntime(settings, OpenAIClient(settings), build_default_registry())
    runtime.tracer = Tracer(session.id)
    print(f"会话：{session.id}")
    print(COMMAND_HINT)

    while True:
        try:
            line = input(f"[{session.id}] 你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            continue
        if line in EXIT_COMMANDS:
            break
        if line.startswith("/"):
            previous_id = session.id
            try:
                session = _handle_command(line, session, store)
            except SessionError as exc:
                print(f"提示：{exc}")
            else:
                if session.id != previous_id:
                    # trace 按会话分文件，切会话后同步切换
                    runtime.tracer = Tracer(session.id)
            continue

        result = runtime.run_turn(session, line)
        _save(store, session)
        print(f"助手 > {result.answer}")

    _save(store, session)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
