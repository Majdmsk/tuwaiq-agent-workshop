"""Student accounts: Google sign-in, sessions, saved scores and chat history.

No passwords are stored anywhere: Google checks the password, we only keep the
student's Google id, email and name. Everything else (scores, conversations)
is tied to that student and kept in one SQLite file.

Usage from the server:
    store = StudentStore(config.STUDENTS_DB)
    info  = verify_google_token(id_token_from_frontend, config.GOOGLE_CLIENT_ID)  # sub, email, name
    sid   = store.upsert_student(info)
    token = store.create_session(sid)                     # put in an HttpOnly cookie
    sid   = store.student_for_session(token)              # on every request
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time
from pathlib import Path

import config

ALLOWED_DOMAIN = config.ALLOWED_EMAIL_DOMAIN
SESSION_DAYS = 30  # a sign-in is remembered this long, or until the student signs out

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id          INTEGER PRIMARY KEY,
    google_sub  TEXT UNIQUE NOT NULL,
    email       TEXT UNIQUE NOT NULL,
    name        TEXT,
    created_at  REAL NOT NULL,
    last_login  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,           -- the cookie value is never stored, only its hash
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    expires_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scores (
    student_id    INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    course_id     TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    score         REAL NOT NULL,
    updated_at    REAL NOT NULL,
    PRIMARY KEY (student_id, course_id, assessment_id)
);
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    created_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
"""


class AuthError(Exception):
    """Sign-in refused; the message is safe to show to the student."""


GOOGLE_TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


def verify_google_token(id_token: str, client_id: str) -> dict:
    """Ask Google whether the sign-in token from the browser is real, and return {sub, email, name}.

    Uses only the standard library (like chat_server.py): Google's tokeninfo endpoint checks the
    signature and expiry; we then check the token was made for OUR app and our email domain.
    """
    import json
    import urllib.error
    import urllib.parse
    import urllib.request

    if not id_token or not client_id:
        raise AuthError("تسجيل الدخول بـ Google غير مفعّل على هذا السيرفر.")
    url = GOOGLE_TOKENINFO + "?" + urllib.parse.urlencode({"id_token": id_token})
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            claims = json.load(response)
    except urllib.error.HTTPError as e:  # 400 = invalid or expired token
        raise AuthError("تعذّر التحقق من حساب Google. جرّب تسجّل الدخول مرة ثانية.") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise AuthError("ما قدرنا نوصل لـ Google. تأكد من الإنترنت وجرّب مرة ثانية.") from e
    if claims.get("aud") != client_id or claims.get("iss") not in GOOGLE_ISSUERS:
        raise AuthError("هذا الدخول ليس لهذا التطبيق.")
    if float(claims.get("exp", 0)) < time.time():
        raise AuthError("انتهت صلاحية الدخول. سجّل الدخول مرة ثانية.")
    return check_claims(claims)


def check_claims(claims: dict) -> dict:
    """Apply our own rules to Google's verified claims (split out so it can be tested)."""
    email = (claims.get("email") or "").lower()
    if str(claims.get("email_verified")).lower() != "true":  # tokeninfo sends "true" as text
        raise AuthError("إيميل Google هاد مش مؤكَّد.")
    if not email.endswith("@" + ALLOWED_DOMAIN):
        raise AuthError(f"ادخل بإيميلك الجامعي (@{ALLOWED_DOMAIN}).")
    return {"sub": claims["sub"], "email": email, "name": claims.get("name") or email.split("@")[0]}


def _locked(method):
    """Run a StudentStore method while holding its lock (one database write at a time)."""
    import functools

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class StudentStore:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()  # chat_server.py answers requests in parallel threads

    # ---- students & sessions -------------------------------------------------
    @_locked
    def upsert_student(self, info: dict) -> int:
        now = time.time()
        self.db.execute(
            """INSERT INTO students (google_sub, email, name, created_at, last_login)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(google_sub) DO UPDATE SET email=excluded.email,
                   name=excluded.name, last_login=excluded.last_login""",
            (info["sub"], info["email"], info["name"], now, now),
        )
        self.db.commit()
        return self.db.execute("SELECT id FROM students WHERE google_sub=?", (info["sub"],)).fetchone()["id"]

    @_locked
    def get_student(self, student_id: int) -> dict | None:
        r = self.db.execute("SELECT id, email, name FROM students WHERE id=?", (student_id,)).fetchone()
        return dict(r) if r else None

    @_locked
    def create_session(self, student_id: int) -> str:
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                        (_hash(token), student_id, time.time() + SESSION_DAYS * 86400))
        self.db.commit()
        return token

    @_locked
    def student_for_session(self, token: str | None) -> int | None:
        if not token:
            return None
        r = self.db.execute("SELECT student_id, expires_at FROM sessions WHERE token_hash=?",
                            (_hash(token),)).fetchone()
        if not r:
            return None
        if r["expires_at"] < time.time():
            self.delete_session(token)
            return None
        return r["student_id"]

    @_locked
    def delete_session(self, token: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))
        self.db.commit()

    # ---- scores --------------------------------------------------------------
    @_locked
    def save_score(self, student_id: int, course_id: str, assessment_id: str, score: float) -> None:
        score = float(score)
        if not 0 <= score <= 100:
            raise ValueError("score must be between 0 and 100")
        self.db.execute(
            """INSERT INTO scores VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(student_id, course_id, assessment_id)
               DO UPDATE SET score=excluded.score, updated_at=excluded.updated_at""",
            (student_id, course_id, assessment_id, score, time.time()),
        )
        self.db.commit()

    @_locked
    def get_scores(self, student_id: int, course_id: str | None = None) -> dict:
        """{course_id: {assessment_id: score}} — the same shape the advisor tools take."""
        q, args = "SELECT course_id, assessment_id, score FROM scores WHERE student_id=?", [student_id]
        if course_id:
            q += " AND course_id=?"
            args.append(course_id)
        out: dict = {}
        for r in self.db.execute(q, args):
            out.setdefault(r["course_id"], {})[r["assessment_id"]] = r["score"]
        return out

    @_locked
    def delete_score(self, student_id: int, course_id: str, assessment_id: str) -> None:
        self.db.execute("DELETE FROM scores WHERE student_id=? AND course_id=? AND assessment_id=?",
                        (student_id, course_id, assessment_id))
        self.db.commit()

    # ---- conversations -------------------------------------------------------
    @_locked
    def new_conversation(self, student_id: int, first_question: str) -> int:
        now = time.time()
        title = " ".join(first_question.split())[:60] or "محادثة جديدة"
        cur = self.db.execute(
            "INSERT INTO conversations (student_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (student_id, title, now, now))
        self.db.commit()
        return cur.lastrowid

    def _own(self, student_id: int, conversation_id: int) -> None:
        r = self.db.execute("SELECT 1 FROM conversations WHERE id=? AND student_id=?",
                            (conversation_id, student_id)).fetchone()
        if not r:  # never let one student read or write another student's chat
            raise PermissionError("conversation not found")

    @_locked
    def add_message(self, student_id: int, conversation_id: int, role: str, content: str) -> None:
        self._own(student_id, conversation_id)
        now = time.time()
        self.db.execute("INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                        (conversation_id, role, content, now))
        self.db.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conversation_id))
        self.db.commit()

    @_locked
    def list_conversations(self, student_id: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT id, title, updated_at FROM conversations WHERE student_id=? ORDER BY updated_at DESC",
            (student_id,))]

    @_locked
    def get_messages(self, student_id: int, conversation_id: int, last: int | None = None) -> list[dict]:
        """Messages oldest first; `last` keeps only the most recent N (for the model's context)."""
        self._own(student_id, conversation_id)
        rows = [dict(r) for r in self.db.execute(
            "SELECT role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id",
            (conversation_id,))]
        return rows[-last:] if last else rows

    @_locked
    def delete_conversation(self, student_id: int, conversation_id: int) -> None:
        self._own(student_id, conversation_id)
        self.db.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
        self.db.commit()

    # ---- privacy -------------------------------------------------------------
    @_locked
    def delete_student(self, student_id: int) -> None:
        """'Delete my data': removes the account, sessions, scores and every conversation."""
        self.db.execute("DELETE FROM students WHERE id=?", (student_id,))
        self.db.commit()
