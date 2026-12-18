"""命令行入口：基于 REPL 的最小 Agent 交互。"""

from __future__ import annotations

import argparse
import sys

from agent.config import ConfigError, load_settings
from agent.llm import OpenAIClient
from agent.runtime import AgentRuntime
from agent.session import Session
from agent.tools.base import build_default_registry

EXIT_COMMANDS = {"/exit", "/quit"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="最小可用 Agent Harness")
    parser.add_argument("--session", default="default", help="会话 id，用于隔离不同窗口的状态")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 1

    runtime = AgentRuntime(settings, OpenAIClient(settings), build_default_registry())
    session = Session(id=args.session)

    print(f"会话：{session.id}（输入 {', '.join(sorted(EXIT_COMMANDS))} 退出）")
    while True:
        try:
            line = input("你 > ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        line = line.strip()
        if not line:
            continue
        if line in EXIT_COMMANDS:
            break

        result = runtime.run_turn(session, line)
        print(f"助手 > {result.answer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
