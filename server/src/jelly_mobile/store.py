"""Members, invites and login tokens (SQLite).

Tokens and invite codes are stored as SHA-256 only, so a leaked database file
does not let anyone log in. They are random 144-bit+ strings, so a plain hash is
enough (no salt or slow hash needed).
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

PAGES = ("A", "B", "admin")
MAX_MEMBERS = 10                       # requirement: at most 10 people
INVITE_TTL_S = 7 * 24 * 3600
TOKEN_TTL_S = 90 * 24 * 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    line_sub TEXT UNIQUE,              -- NULL for members added from the command line
    name TEXT NOT NULL,
    page TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code_hash TEXT PRIMARY KEY,
    page TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_by INTEGER                    -- member id; an invite works once
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL
);
"""


class StoreError(Exception):
    """`code` goes to the app, the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Member:
    id: int
    name: str
    page: str


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _check_page(page: str) -> None:
    if page not in PAGES:
        raise StoreError("bad_page", f"page ต้องเป็นหนึ่งใน {', '.join(PAGES)}")


class Store:
    def __init__(self, path: Path | str, now=time.time):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._now = now
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA foreign_keys = ON")
        with self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    # ---- members

    def _insert_member(self, name: str, page: str, line_sub: str | None) -> Member:
        if self._db.execute("SELECT COUNT(*) FROM members").fetchone()[0] >= MAX_MEMBERS:
            raise StoreError("full", f"สมาชิกครบ {MAX_MEMBERS} คนแล้ว")
        cur = self._db.execute(
            "INSERT INTO members (line_sub, name, page, created_at) VALUES (?, ?, ?, ?)",
            (line_sub, name, page, self._now()))
        return Member(cur.lastrowid, name, page)

    def add_member(self, name: str, page: str) -> Member:
        """A member without LINE: for the first admin and for testing."""
        _check_page(page)
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            return self._insert_member(name, page, None)

    def members(self) -> list[Member]:
        with self._lock:
            return [Member(*r) for r in self._db.execute("SELECT id, name, page FROM members ORDER BY id")]

    def remove_member(self, member_id: int) -> bool:
        """Also drops the member's tokens, so they are logged out at once."""
        with self._lock, self._db:
            return self._db.execute("DELETE FROM members WHERE id = ?", (member_id,)).rowcount > 0

    # ---- invites and login

    def create_invite(self, page: str) -> tuple[str, float]:
        _check_page(page)
        code, expires = secrets.token_urlsafe(18), self._now() + INVITE_TTL_S
        with self._lock, self._db:
            self._db.execute("INSERT INTO invites (code_hash, page, expires_at) VALUES (?, ?, ?)",
                             (_hash(code), page, expires))
        return code, expires

    def login_line(self, line_sub: str, name: str, invite: str | None) -> Member:
        """Existing LINE user -> their member. New one -> needs an unused invite."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute("SELECT id, name, page FROM members WHERE line_sub = ?",
                                   (line_sub,)).fetchone()
            if row:
                return Member(*row)
            inv = self._db.execute(
                "SELECT page FROM invites WHERE code_hash = ? AND used_by IS NULL AND expires_at > ?",
                (_hash(invite or ""), self._now())).fetchone()
            if inv is None:
                raise StoreError("invite_required", "ต้องมีลิงก์เชิญที่ยังไม่หมดอายุและยังไม่ถูกใช้")
            member = self._insert_member(name, inv[0], line_sub)
            self._db.execute("UPDATE invites SET used_by = ? WHERE code_hash = ?",
                             (member.id, _hash(invite)))
            return member

    # ---- tokens

    def issue_token(self, member_id: int) -> str:
        token, now = secrets.token_urlsafe(32), self._now()
        with self._lock, self._db:
            self._db.execute("DELETE FROM tokens WHERE expires_at <= ?", (now,))
            self._db.execute("INSERT INTO tokens (token_hash, member_id, expires_at) VALUES (?, ?, ?)",
                             (_hash(token), member_id, now + TOKEN_TTL_S))
        return token

    def member_for_token(self, token: str) -> Member | None:
        with self._lock:
            row = self._db.execute(
                "SELECT m.id, m.name, m.page FROM tokens t JOIN members m ON m.id = t.member_id "
                "WHERE t.token_hash = ? AND t.expires_at > ?", (_hash(token), self._now())).fetchone()
        return Member(*row) if row else None
