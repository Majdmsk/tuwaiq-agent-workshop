"""Tests for student_store.py. Run: python -m pytest tests/test_student_store.py -v"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time
import pytest
import student_store as ss
from student_store import StudentStore, AuthError, check_claims

A = {"sub": "g-1", "email": "s202112345@kfupm.edu.sa", "name": "Ahmad"}
B = {"sub": "g-2", "email": "s202199999@kfupm.edu.sa", "name": "Sara"}


@pytest.fixture
def store(tmp_path):
    return StudentStore(tmp_path / "students.db")


def test_only_verified_university_emails():
    ok = check_claims({"sub": "x", "email": "S202112345@KFUPM.EDU.SA", "email_verified": True})
    assert ok["email"] == "s202112345@kfupm.edu.sa"
    with pytest.raises(AuthError):
        check_claims({"sub": "x", "email": "someone@gmail.com", "email_verified": True})
    with pytest.raises(AuthError):
        check_claims({"sub": "x", "email": "s1@kfupm.edu.sa", "email_verified": False})
    with pytest.raises(AuthError):  # look-alike domain
        check_claims({"sub": "x", "email": "a@evilkfupm.edu.sa", "email_verified": True})


def test_same_google_account_is_the_same_student(store):
    a1 = store.upsert_student(A)
    a2 = store.upsert_student({**A, "name": "Ahmad K."})
    assert a1 == a2 and store.get_student(a1)["name"] == "Ahmad K."


def test_no_password_or_raw_token_is_stored(store, tmp_path):
    token = store.create_session(store.upsert_student(A))
    dump = "\n".join(store.db.iterdump())
    assert token not in dump and "password" not in dump.lower()


def test_session_remembers_and_expires(store, monkeypatch):
    sid = store.upsert_student(A)
    token = store.create_session(sid)
    assert store.student_for_session(token) == sid
    assert store.student_for_session("made-up") is None
    monkeypatch.setattr(ss.time, "time", lambda: time.time_ns() / 1e9 + 31 * 86400)
    assert store.student_for_session(token) is None


def test_logout(store):
    token = store.create_session(store.upsert_student(A))
    store.delete_session(token)
    assert store.student_for_session(token) is None


def test_scores_are_remembered_and_updated(store):
    sid = store.upsert_student(A)
    store.save_score(sid, "MATH101-01", "Hw1", 90)
    store.save_score(sid, "MATH101-01", "Mid", 70)
    store.save_score(sid, "MATH101-01", "Mid", 75)  # corrected later
    assert store.get_scores(sid) == {"MATH101-01": {"Hw1": 90.0, "Mid": 75.0}}
    with pytest.raises(ValueError):
        store.save_score(sid, "MATH101-01", "Q1", 130)


def test_conversations_are_remembered_in_order(store):
    sid = store.upsert_student(A)
    cid = store.new_conversation(sid, "What do I need for B+?")
    store.add_message(sid, cid, "user", "What do I need for B+?")
    store.add_message(sid, cid, "assistant", "More than 89.2%.")
    store.add_message(sid, cid, "user", "And for A?")
    assert [m["role"] for m in store.get_messages(sid, cid)] == ["user", "assistant", "user"]
    assert [m["content"] for m in store.get_messages(sid, cid, last=2)] == ["More than 89.2%.", "And for A?"]
    assert store.list_conversations(sid)[0]["title"] == "What do I need for B+?"


def test_students_cannot_see_each_other(store):
    a, b = store.upsert_student(A), store.upsert_student(B)
    cid = store.new_conversation(a, "private question")
    store.save_score(a, "MATH101-01", "Hw1", 90)
    with pytest.raises(PermissionError):
        store.get_messages(b, cid)
    with pytest.raises(PermissionError):
        store.add_message(b, cid, "user", "hi")
    assert store.get_scores(b) == {} and store.list_conversations(b) == []


def test_delete_my_data_removes_everything(store):
    sid = store.upsert_student(A)
    token = store.create_session(sid)
    cid = store.new_conversation(sid, "q")
    store.add_message(sid, cid, "user", "q")
    store.save_score(sid, "MATH101-01", "Hw1", 90)
    store.delete_student(sid)
    for table in ("students", "sessions", "scores", "conversations", "messages"):
        assert store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert store.student_for_session(token) is None
