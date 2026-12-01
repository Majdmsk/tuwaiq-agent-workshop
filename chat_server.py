"""
chat_server.py - a web chat for asking questions about KFUPM documents.

    python chat_server.py            then open http://localhost:8000

The page (a React app in frontend/, built into frontend/dist) sends each question to POST /api/chat. The server passes it to
agent.run_agent(), which searches the documents (rag.py) and asks the LLM (llm.py) for an
answer with [source] citations. Only the Python standard library is used, so nothing new to install.

Student accounts (optional): put GOOGLE_CLIENT_ID in .env and students sign in with their
@kfupm.edu.sa Google account. Their scores and conversations are then saved (student_store.py), so the
advisor remembers them next time. Without GOOGLE_CLIENT_ID the chat works as before and saves nothing.
"""
import json
import mimetypes
import os
import re
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import advisor_tools
import agent
import config
import rag
import student_store

DIST = config.ROOT / "frontend" / "dist"  # the built React app
PORT = int(os.environ.get("PORT", "8000"))
COOKIE = "advisor_session"
_lock = threading.Lock()  # one question at a time: the store and free LLM tiers are not built for parallel calls
_store = None


def get_store():
    """The student database, opened the first time it is needed."""
    global _store
    if _store is None:
        _store = student_store.StudentStore(config.STUDENTS_DB)
    return _store


def sign_in_enabled():
    return bool(config.GOOGLE_CLIENT_ID)


def list_courses():
    """Published courses with their assessments, for the 'My scores' panel."""
    courses = []
    for file in sorted(advisor_tools.COURSES.glob("*.json")):
        policy = advisor_tools.load_course(file.stem)
        if not policy or policy.get("status") not in ("published", "locked"):
            continue
        courses.append({"id": file.stem, "assessments": [
            {"id": a["id"], "title": a.get("title", a["id"]), "weight": a["weight"]} for a in policy["assessments"]]})
    return courses


def agent_history(messages):
    """Saved messages -> the history format run_agent expects (answers are kept as JSON, as the loop writes them)."""
    return [{"role": m["role"],
             "content": m["content"] if m["role"] == "user" else json.dumps({"answer": m["content"]}, ensure_ascii=False)}
            for m in messages]


class ChatHandler(BaseHTTPRequestHandler):
    # ---------------------------------------------------------------- sending
    def _send(self, status, body, content_type, headers=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status, payload, headers=None):
        self._send(status, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8", headers)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        return body

    # ---------------------------------------------------------------- who is asking
    def _session_token(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        return cookie[COOKIE].value if COOKIE in cookie else None

    def _student_id(self):
        if not sign_in_enabled():
            return None
        return get_store().student_for_session(self._session_token())

    def _cookie_header(self, token, max_age):
        # HttpOnly: page scripts cannot read it. SameSite=Lax: other sites cannot send it with their requests.
        return {"Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax"}

    def _need_student(self):
        """The signed-in student's id, or None after sending 401."""
        sid = self._student_id()
        if sid is None:
            self._send_json(401, {"error": "سجّل الدخول أول."})
        return sid

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self._send_json(200, {"ok": True, "chunks": len(rag.get_store()["chunks"]),
                                         "corpus": config.CORPUS_DIR.name, "provider": config.LLM_PROVIDER})
        if path == "/api/me":
            sid = self._student_id()
            return self._send_json(200, {"sign_in": sign_in_enabled(), "client_id": config.GOOGLE_CLIENT_ID,
                                         "domain": config.ALLOWED_EMAIL_DOMAIN,
                                         "user": get_store().get_student(sid) if sid else None})
        if path == "/api/courses":
            return self._send_json(200, {"courses": list_courses()})
        if path == "/api/scores":
            sid = self._need_student()
            if sid is not None:
                self._send_json(200, {"scores": get_store().get_scores(sid)})
            return
        if path == "/api/conversations":
            sid = self._need_student()
            if sid is not None:
                self._send_json(200, {"conversations": get_store().list_conversations(sid)})
            return
        match = re.fullmatch(r"/api/conversations/(\d+)", path)
        if match:
            sid = self._need_student()
            if sid is None:
                return
            try:
                messages = get_store().get_messages(sid, int(match[1]))
            except PermissionError:
                return self._send_json(404, {"error": "المحادثة مش موجودة."})
            return self._send_json(200, {"messages": messages})
        if path.startswith("/api/"):
            return self._send_json(404, {"error": "not found"})
        self._send_static()

    def _send_static(self):
        """Serve the built React app from frontend/dist (run `npm run build` in frontend/ first)."""
        path = self.path.split("?")[0].lstrip("/") or "index.html"
        file = (DIST / path).resolve()
        if not file.is_relative_to(DIST.resolve()) or not file.is_file():
            file = DIST / "index.html"  # unknown paths get the app itself
        if not file.is_file():
            return self._send(500, "React app not built: run `npm install` and `npm run build` in frontend/",
                              "text/plain; charset=utf-8")
        data = file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------------------------------------------------------------- POST
    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            body = self._read_json()
        except (ValueError, TypeError):
            return self._send_json(400, {"error": "bad JSON"})

        if path == "/api/login":
            if not sign_in_enabled():
                return self._send_json(400, {"error": "تسجيل الدخول غير مفعّل."})
            try:
                info = student_store.verify_google_token(str(body.get("credential", "")), config.GOOGLE_CLIENT_ID)
            except student_store.AuthError as e:
                return self._send_json(401, {"error": str(e)})
            store = get_store()
            sid = store.upsert_student(info)
            token = store.create_session(sid)
            return self._send_json(200, {"user": store.get_student(sid)},
                                   self._cookie_header(token, student_store.SESSION_DAYS * 86400))

        if path == "/api/logout":
            token = self._session_token()
            if token and sign_in_enabled():
                get_store().delete_session(token)
            return self._send_json(200, {"ok": True}, self._cookie_header("", 0))

        if path == "/api/scores":
            sid = self._need_student()
            if sid is None:
                return
            course_id, assessment_id = str(body.get("course_id", "")), str(body.get("assessment_id", ""))
            course = {c["id"]: c for c in list_courses()}.get(course_id)
            if not course or assessment_id not in {a["id"] for a in course["assessments"]}:
                return self._send_json(400, {"error": "المادة أو التقييم غير موجود."})
            score = body.get("score")
            if score in (None, ""):
                get_store().delete_score(sid, course_id, assessment_id)
            else:
                try:
                    get_store().save_score(sid, course_id, assessment_id, float(score))
                except (TypeError, ValueError):
                    return self._send_json(400, {"error": "الدرجة لازم تكون رقم من 0 لـ 100."})
            return self._send_json(200, {"scores": get_store().get_scores(sid)})

        if path == "/api/chat":
            return self._chat(body)
        return self._send_json(404, {"error": "not found"})

    def _chat(self, body):
        question = str(body.get("question", "")).strip()
        if not question:
            return self._send_json(400, {"error": "empty question"})

        conversation_id, scores = None, None
        if sign_in_enabled():
            sid = self._need_student()
            if sid is None:
                return
            store = get_store()
            try:
                conversation_id = int(body["conversation_id"]) if body.get("conversation_id") else None
                # Only the last few turns go to the model (config.MAX_HISTORY_TURNS), straight from the database.
                history = agent_history(store.get_messages(sid, conversation_id, last=2 * config.MAX_HISTORY_TURNS)
                                        ) if conversation_id else []
            except (PermissionError, ValueError, TypeError):
                return self._send_json(404, {"error": "المحادثة مش موجودة."})
            scores = store.get_scores(sid)
        else:
            history = body.get("history") or []
            if not isinstance(history, list):
                return self._send_json(400, {"error": "history must be a list"})

        with _lock:
            try:
                result = agent.run_agent(question, history=history, student_scores=scores)
            except Exception as e:  # e.g. missing API key: show it in the chat instead of crashing
                return self._send_json(500, {"error": f"{type(e).__name__}: {e}"})

        if sign_in_enabled():
            if conversation_id is None:
                conversation_id = store.new_conversation(sid, question)
            store.add_message(sid, conversation_id, "user", question)
            store.add_message(sid, conversation_id, "assistant", result["answer"])

        # Send back the text of each cited chunk too, so the page can show where the answer came from.
        chunks = {chunk["id"]: chunk for chunk in rag.get_store()["chunks"]}
        sources = [{"id": cid, "text": chunks[cid]["text"]} for cid in result["sources"] if cid in chunks]
        self._send_json(200, {"answer": result["answer"], "sources": sources, "history": result["history"],
                              "seconds": result["seconds"], "tools": result["tools_used"],
                              "conversation_id": conversation_id})

    # ---------------------------------------------------------------- DELETE
    def do_DELETE(self):
        path = self.path.split("?")[0]
        sid = self._need_student()
        if sid is None:
            return
        match = re.fullmatch(r"/api/conversations/(\d+)", path)
        if match:
            try:
                get_store().delete_conversation(sid, int(match[1]))
            except PermissionError:
                return self._send_json(404, {"error": "المحادثة مش موجودة."})
            return self._send_json(200, {"ok": True})
        if path == "/api/me":  # "delete my data": account, scores, chats, sessions
            get_store().delete_student(sid)
            return self._send_json(200, {"ok": True}, self._cookie_header("", 0))
        self._send_json(404, {"error": "not found"})

    def log_message(self, fmt, *args):  # quieter console: only errors
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    print(f"Building the index for {config.CORPUS_DIR} (first run downloads the embedding model) ...")
    rag.get_store()
    print("Student sign-in:", "ON (Google)" if sign_in_enabled() else "OFF (add GOOGLE_CLIENT_ID to .env to turn it on)")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), ChatHandler)  # fails here if the port is already in use
    print(f"KFUPM chat ready: http://localhost:{PORT}  (Ctrl+C to stop)")
    if os.environ.get("OPEN_BROWSER") == "1":  # start.bat: open the page only now that the server answers
        import webbrowser
        webbrowser.open(f"http://localhost:{PORT}")
    server.serve_forever()
