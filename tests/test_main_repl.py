"""REPL 命令测试：新建/切换会话、历史与会话列表、保存失败降级。"""

from __future__ import annotations

import main as cli
from agent.config import ConfigError
from agent.session import Session


def test_new_with_generated_id(store):
    new_session = cli._handle_command("/new", Session(id="default"), store)
    assert new_session.id.startswith("s")
    assert store.exists(new_session.id)


def test_new_with_existing_id_keeps_current(store, capsys):
    store.save(Session(id="work"))
    result = cli._handle_command("/new work", Session(id="default"), store)

    assert result.id == "default"
    assert "已存在" in capsys.readouterr().out


def test_switch_existing_session(store):
    target = Session(id="win1")
    target.append("user", "旧消息", kind="user")
    store.save(target)

    result = cli._handle_command("/switch win1", Session(id="default"), store)

    assert result.id == "win1"
    assert result.messages[0]["content"] == "旧消息"


def test_switch_missing_session_creates_one(store, capsys):
    result = cli._handle_command("/switch brand-new", Session(id="default"), store)

    assert result.id == "brand-new"
    assert "已新建" in capsys.readouterr().out


def test_switch_without_id(store, capsys):
    current = Session(id="default")
    assert cli._handle_command("/switch", current, store) is current
    assert "用法" in capsys.readouterr().out


def test_unknown_command_keeps_session(store, capsys):
    current = Session(id="default")
    assert cli._handle_command("/whatever", current, store) is current
    assert "未知命令" in capsys.readouterr().out


def test_history_prints_summary_todos_and_recent(store, capsys):
    session = Session(id="h")
    session.append("user", "你好", kind="user")
    session.append("assistant", "在的", kind="final")
    session.todos.add("带伞")
    session.summary = "摘要内容"

    cli._handle_command("/history 5", session, store)
    output = capsys.readouterr().out

    assert "摘要内容" in output
    assert "带伞" in output
    assert "你好" in output


def test_sessions_lists_saved_ids(store, capsys):
    store.save(Session(id="a"))
    store.save(Session(id="b"))

    cli._handle_command("/sessions", Session(id="a"), store)
    output = capsys.readouterr().out

    assert "a" in output
    assert "b" in output
    assert "当前" in output


def test_save_failure_only_warns(monkeypatch, store, capsys):
    def boom(session):
        raise OSError("disk full")

    monkeypatch.setattr(store, "save", boom)
    cli._save(store, Session(id="x"))

    assert "警告" in capsys.readouterr().out


def test_main_reports_config_error(monkeypatch, capsys):
    def boom():
        raise ConfigError("缺少必要配置：OPENAI_API_KEY")

    monkeypatch.setattr(cli, "load_settings", boom)
    assert cli.main([]) == 1
    assert "配置错误" in capsys.readouterr().err


def test_main_rejects_invalid_session_id(monkeypatch, settings, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    assert cli.main(["--session", "../evil"]) == 1
    assert "会话错误" in capsys.readouterr().err
