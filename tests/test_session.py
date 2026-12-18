"""Session 测试：序列化、原子落盘、损坏恢复与多会话隔离。"""

from __future__ import annotations

import pytest

from agent.session import Session, SessionError
from agent.tools.todo import TodoStore


def build_session() -> Session:
    session = Session(id="work")
    session.append("user", "帮我记待办", kind="user")
    session.append("assistant", "好的", kind="final")
    session.todos.add("写周报")
    session.summary = "用户想写周报"
    session.turn_id = 3
    return session


def test_dict_roundtrip():
    session = build_session()
    restored = Session.from_dict(session.to_dict())

    assert restored.id == session.id
    assert restored.messages == session.messages
    assert restored.todos.render() == session.todos.render()
    assert restored.summary == session.summary
    assert restored.turn_id == 3


def test_save_and_load(store):
    session = build_session()
    path = store.save(session)

    assert path.exists()
    assert list(path.parent.glob("*.tmp")) == []

    loaded, warning = store.load_or_create("work")
    assert warning is None
    assert loaded.todos.render() == "#1 [ ] 写周报"
    assert loaded.messages[0]["content"] == "帮我记待办"


def test_missing_session_is_created(store):
    session, warning = store.load_or_create("fresh")
    assert warning is None
    assert session.id == "fresh"
    assert session.messages == []


@pytest.mark.parametrize("bad_id", ["", "../evil", "a b", "x" * 65, "会话"])
def test_invalid_session_id_rejected(store, bad_id):
    with pytest.raises(SessionError):
        store.path_for(bad_id)


def test_corrupt_file_is_backed_up(store):
    path = store.path_for("broken")
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    session, warning = store.load_or_create("broken")

    assert session.messages == []
    assert warning is not None and "损坏" in warning
    assert list(path.parent.glob("*.corrupt-*"))


def test_two_sessions_are_isolated(store):
    left, right = Session(id="win1"), Session(id="win2")
    left.todos.add("窗口1的待办")
    right.todos.add("窗口2的待办")
    store.save(left)
    store.save(right)

    loaded_left, _ = store.load_or_create("win1")
    loaded_right, _ = store.load_or_create("win2")

    assert "窗口1的待办" in loaded_left.todos.render()
    assert "窗口2" not in loaded_left.todos.render()
    assert "窗口2的待办" in loaded_right.todos.render()
    assert "窗口1" not in loaded_right.todos.render()
    assert set(store.list_ids()) == {"win1", "win2"}


def test_from_dict_skips_malformed_messages():
    session = Session.from_dict(
        {
            "id": "x",
            "messages": [
                {"role": "user", "content": "正常消息"},
                {"bad": 1},
                "不是对象",
            ],
        }
    )
    assert len(session.messages) == 1
    assert session.messages[0]["kind"] == "message"


def test_todo_store_ids_are_independent():
    first, second = TodoStore(), TodoStore()
    first.add("A")
    second.add("B")
    assert first.render() == "#1 [ ] A"
    assert second.render() == "#1 [ ] B"
