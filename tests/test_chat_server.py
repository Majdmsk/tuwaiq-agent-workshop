"""Tests for the student accounts in chat_server.py, against a real running server.
The LLM, the document index and Google are replaced by small fakes, so no key or network is needed.
Run: python -m pytest tests/test_chat_server.py -v"""
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent
import chat_server
import config
import rag
import student_store

STUDENTS = {
    "token-ahmad": {"sub": "g-1", "email": "s202112345@kfupm.edu.sa", "name": "Ahmad"},
    "token-sara": {"sub": "g-2", "email": "s202199999@kfupm.edu.sa", "name": "Sara"},
}


@pytest.fixture
def server(tmp_path, monkeypatch):
    calls = []

    def fake_agent(question, history=None, student_scores=None):
        calls.append({"question": question, "history": history, "scores": student_scores})
        return {"answer": f"answer to: {question}", "sources": [], "seconds": 0.1, "tools_used": [],
                "history": (history or []) + [{"role": "user", "content": question}]}

    def fake_verify(token, client_id):
        if token not in STUDENTS:
            raise student_store.AuthError("bad token")
        return STUDENTS[token]

    monkeypatch.setattr(agent, "run_agent", fake_agent)
    monkeypatch.setattr(rag, "get_store", lambda: {"chunks": []})
    monkeypatch.setattr(student_store, "verify_google_token", fake_verify)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(config, "STUDENTS_DB", tmp_path / "students.db")
    monkeypatch.setattr(chat_server, "_store", None)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), chat_server.ChatHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", calls
    httpd.shutdown()
    if chat_server._store:
        chat_server._store.db.close()


def call(base, method, path, body=None, cookie=None):
    """Send one request; return (status, json, the session cookie the server set or None)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    if cookie:
        req.add_header("Cookie", f"{chat_server.COOKIE}={cookie}")
    try:
        with urllib.request.urlopen(req) as r:
            status, raw, headers = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        status, raw, headers = e.code, e.read(), e.headers
    set_cookie = headers.get("Set-Cookie", "")
    new_cookie = set_cookie.split(";")[0].split("=", 1)[1] if set_cookie.startswith(chat_server.COOKIE) else None
    return status, json.loads(raw), new_cookie


def login(base, token="token-ahmad"):
    status, body, cookie = call(base, "POST", "/api/login", {"credential": token})
    assert status == 200 and cookie
    return cookie


def test_me_before_and_after_sign_in(server):
    base, _ = server
    status, body, _ = call(base, "GET", "/api/me")
    assert status == 200 and body["sign_in"] is True and body["user"] is None
    cookie = login(base)
    _, body, _ = call(base, "GET", "/api/me", cookie=cookie)
    assert body["user"]["email"] == "s202112345@kfupm.edu.sa"


def test_cookie_is_httponly(server):
    base, _ = server
    req = urllib.request.Request(base + "/api/login", data=json.dumps({"credential": "token-ahmad"}).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        assert "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Lax" in r.headers["Set-Cookie"]


def test_bad_google_token_is_refused(server):
    base, _ = server
    status, body, cookie = call(base, "POST", "/api/login", {"credential": "forged"})
    assert status == 401 and cookie is None


def test_chat_needs_sign_in(server):
    base, calls = server
    status, _, _ = call(base, "POST", "/api/chat", {"question": "hi"})
    assert status == 401 and calls == []


def test_conversation_is_saved_and_remembered(server):
    base, calls = server
    cookie = login(base)
    _, first, _ = call(base, "POST", "/api/chat", {"question": "What do I need for B+?"}, cookie)
    cid = first["conversation_id"]
    assert cid and calls[-1]["history"] == []

    call(base, "POST", "/api/chat", {"question": "And for A?", "conversation_id": cid}, cookie)
    # the follow-up got the earlier turn from the database, in the agent's history format
    assert calls[-1]["history"] == [
        {"role": "user", "content": "What do I need for B+?"},
        {"role": "assistant", "content": json.dumps({"answer": "answer to: What do I need for B+?"})},
    ]
    _, convs, _ = call(base, "GET", "/api/conversations", cookie=cookie)
    assert [c["title"] for c in convs["conversations"]] == ["What do I need for B+?"]
    _, msgs, _ = call(base, "GET", f"/api/conversations/{cid}", cookie=cookie)
    assert [m["role"] for m in msgs["messages"]] == ["user", "assistant", "user", "assistant"]


def test_only_recent_turns_go_to_the_model(server):
    base, calls = server
    cookie = login(base)
    _, first, _ = call(base, "POST", "/api/chat", {"question": "q0"}, cookie)
    cid = first["conversation_id"]
    for i in range(1, 6):
        call(base, "POST", "/api/chat", {"question": f"q{i}", "conversation_id": cid}, cookie)
    assert len(calls[-1]["history"]) == 2 * config.MAX_HISTORY_TURNS
    assert calls[-1]["history"][0]["content"] == f"q{5 - config.MAX_HISTORY_TURNS}"


def test_saved_scores_reach_the_agent(server):
    base, calls = server
    cookie = login(base)
    status, body, _ = call(base, "POST", "/api/scores",
                           {"course_id": "MATH101-01", "assessment_id": "Mid", "score": 70}, cookie)
    assert status == 200 and body["scores"] == {"MATH101-01": {"Mid": 70.0}}
    call(base, "POST", "/api/chat", {"question": "How am I doing?"}, cookie)
    assert calls[-1]["scores"] == {"MATH101-01": {"Mid": 70.0}}
    # clearing a score removes it
    _, body, _ = call(base, "POST", "/api/scores",
                      {"course_id": "MATH101-01", "assessment_id": "Mid", "score": None}, cookie)
    assert body["scores"] == {}


@pytest.mark.parametrize("payload", [
    {"course_id": "MATH101-01", "assessment_id": "midterm", "score": 70},   # wrong assessment id
    {"course_id": "PHYS999-01", "assessment_id": "Mid", "score": 70},       # no such course
    {"course_id": "MATH101-01", "assessment_id": "Mid", "score": 130},      # out of range
    {"course_id": "MATH101-01", "assessment_id": "Mid", "score": "lots"},   # not a number
])
def test_bad_scores_are_refused(server, payload):
    base, _ = server
    status, _, _ = call(base, "POST", "/api/scores", payload, login(base))
    assert status == 400


def test_students_cannot_read_each_other(server):
    base, _ = server
    ahmad, sara = login(base, "token-ahmad"), login(base, "token-sara")
    _, first, _ = call(base, "POST", "/api/chat", {"question": "private"}, ahmad)
    cid = first["conversation_id"]
    assert call(base, "GET", f"/api/conversations/{cid}", cookie=sara)[0] == 404
    assert call(base, "POST", "/api/chat", {"question": "x", "conversation_id": cid}, sara)[0] == 404
    assert call(base, "DELETE", f"/api/conversations/{cid}", cookie=sara)[0] == 404
    assert call(base, "GET", "/api/conversations", cookie=sara)[1]["conversations"] == []


def test_logout_ends_the_session(server):
    base, _ = server
    cookie = login(base)
    call(base, "POST", "/api/logout", {}, cookie)
    assert call(base, "GET", "/api/me", cookie=cookie)[1]["user"] is None


def test_delete_my_data(server):
    base, _ = server
    cookie = login(base)
    call(base, "POST", "/api/chat", {"question": "q"}, cookie)
    assert call(base, "DELETE", "/api/me", cookie=cookie)[0] == 200
    assert call(base, "GET", "/api/me", cookie=cookie)[1]["user"] is None
    # signing in again starts from nothing
    fresh = login(base)
    assert call(base, "GET", "/api/conversations", cookie=fresh)[1]["conversations"] == []


def test_without_client_id_chat_works_as_before(server, monkeypatch):
    base, calls = server
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "")
    history = [{"role": "user", "content": "earlier"}]
    status, body, _ = call(base, "POST", "/api/chat", {"question": "hi", "history": history})
    assert status == 200 and calls[-1]["history"] == history and calls[-1]["scores"] is None
    assert body["conversation_id"] is None
    assert call(base, "GET", "/api/me")[1]["sign_in"] is False


def test_courses_list(server):
    base, _ = server
    courses = call(base, "GET", "/api/courses")[1]["courses"]
    math = next(c for c in courses if c["id"] == "MATH101-01")
    assert [a["id"] for a in math["assessments"]] == ["Hw1", "Q1", "Hw2", "Mid", "Q2", "Proj", "Final"]
