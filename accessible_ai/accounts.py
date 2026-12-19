"""People, phones and sign-in codes for the hosted app.

Device secrets, codes and admin sessions are stored only as hashes. Each person's current
personal link is also kept readable in `links`, so the owner can copy it again from /admin.

An invite code is the person's personal link: whoever has it opens that person's app, on any
browser, with no sign-in step. It never expires and stops working when the person is revoked or
a newer link replaces it. A camera pairing code works once within PAIRING_TTL.
"""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

OWNER_ID = "owner"
PAIRING_TTL = 600
DEVICE_IDLE_LIMIT = 180 * 24 * 3600
TOUCH_INTERVAL = 600
ADMIN_SESSION_TTL = 30 * 24 * 3600
MAX_NAME = 40

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL, revoked_at REAL,
    answers_total INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS devices(
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('viewer','camera')), secret_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL, last_seen REAL NOT NULL, revoked_at REAL);
CREATE TABLE IF NOT EXISTS codes(
    hash TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('invite','pair')),
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL, used_at REAL);
CREATE TABLE IF NOT EXISTS links(
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, secret TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admin_sessions(
    hash TEXT PRIMARY KEY, email TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usage(
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
    answers INTEGER NOT NULL, PRIMARY KEY(user_id, day));
"""


class AccountError(ValueError):
    pass


@dataclass(frozen=True)
class Device:
    id: str
    user_id: str
    role: str  # "viewer" (the app page) or "camera" (the phone camera page)


def digest(secret):
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class AccountStore:
    def __init__(self, path, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(SCHEMA)
        except sqlite3.DatabaseError:
            self.db.close()  # do not leak the file handle when the database is unusable
            raise
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass  # Windows
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO users(id, name, created_at) VALUES(?,?,?)",
                            (OWNER_ID, "Owner", self.clock()))

    def close(self):
        with self.lock:
            self.db.close()

    def _day(self):
        return time.strftime("%Y-%m-%d", time.gmtime(self.clock()))

    def _active_user(self, user_id):
        row = self.db.execute("SELECT revoked_at FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None or row["revoked_at"] is not None:
            raise AccountError("That person does not exist or was revoked.")

    def create_user(self, name):
        name = (name or "").strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= MAX_NAME or any(ord(c) < 32 for c in name):
            raise AccountError(f"Use a name of 1 to {MAX_NAME} characters.")
        user_id = secrets.token_hex(6)
        with self.lock:
            self.db.execute("INSERT INTO users(id, name, created_at) VALUES(?,?,?)",
                            (user_id, name, self.clock()))
        return {"id": user_id, "name": name}

    def user_ids(self):
        with self.lock:
            return [r["id"] for r in self.db.execute("SELECT id FROM users")]

    def _new_code(self, kind, user_id, expires_at):
        with self.lock:
            self._active_user(user_id)
            secret = secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO codes(hash, kind, user_id, expires_at) VALUES(?,?,?,?)",
                            (digest(secret), kind, user_id, expires_at))
            return secret

    def new_invite(self, user_id):
        """A reusable invite with no expiry. Any older invite for this person stops working."""
        with self.lock:
            self._active_user(user_id)
            self.db.execute(
                "UPDATE codes SET used_at=? WHERE user_id=? AND kind='invite' AND used_at IS NULL",
                (self.clock(), user_id))
            return self._keep_link(user_id, self._new_code("invite", user_id, 0))

    def _keep_link(self, user_id, secret):
        self.db.execute("INSERT OR REPLACE INTO links(user_id, secret) VALUES(?,?)",
                        (user_id, secret))
        return secret

    def personal_link(self, user_id):
        """This person's current link, the same one every time. A person added before links
        were kept gets a new one; their earlier link keeps working until revoked or replaced."""
        with self.lock:
            self._active_user(user_id)
            row = self.db.execute("SELECT secret FROM links WHERE user_id=?", (user_id,)).fetchone()
            if row is not None and self.link_user(row["secret"]) == user_id:
                return row["secret"]
            return self._keep_link(user_id, self._new_code("invite", user_id, 0))

    def new_pairing(self, user_id):
        return self._new_code("pair", user_id, self.clock() + PAIRING_TTL)

    def redeem(self, secret):
        """Sign a new phone in with a code. Returns (device secret, Device). Raises AccountError."""
        failure = AccountError("This link no longer works.")
        if not isinstance(secret, str) or not secret:
            raise failure
        now = self.clock()
        with self.lock:
            row = self.db.execute("SELECT kind, user_id, used_at FROM codes WHERE hash=?",
                                  (digest(secret),)).fetchone()
            if row is None or row["used_at"] is not None:
                raise failure
            if row["kind"] == "pair":
                claimed = self.db.execute(
                    "UPDATE codes SET used_at=? WHERE hash=? AND used_at IS NULL AND expires_at>?",
                    (now, digest(secret), now)).rowcount
                if claimed != 1:
                    raise failure
            try:
                self._active_user(row["user_id"])
            except AccountError:
                raise failure from None
            device_secret = secrets.token_urlsafe(32)
            device = Device(secrets.token_hex(6), row["user_id"],
                            "viewer" if row["kind"] == "invite" else "camera")
            self.db.execute(
                "INSERT INTO devices(id, user_id, role, secret_hash, created_at, last_seen) "
                "VALUES(?,?,?,?,?,?)",
                (device.id, device.user_id, device.role, digest(device_secret), now, now))
            return device_secret, device

    def link_user(self, secret):
        """The person a personal link (a live invite code) belongs to, or None."""
        if not isinstance(secret, str) or not secret:
            return None
        with self.lock:
            row = self.db.execute(
                "SELECT c.user_id FROM codes c JOIN users u ON u.id = c.user_id "
                "WHERE c.hash=? AND c.kind='invite' AND c.used_at IS NULL "
                "AND u.revoked_at IS NULL",
                (digest(secret),)).fetchone()
        return row["user_id"] if row else None

    def authenticate(self, secret):
        if not isinstance(secret, str) or not secret:
            return None
        now = self.clock()
        with self.lock:
            row = self.db.execute(
                "SELECT d.id, d.user_id, d.role, d.last_seen FROM devices d "
                "JOIN users u ON u.id = d.user_id "
                "WHERE d.secret_hash=? AND d.revoked_at IS NULL AND u.revoked_at IS NULL",
                (digest(secret),)).fetchone()
            if row is None or now - row["last_seen"] > DEVICE_IDLE_LIMIT:
                return None
            if now - row["last_seen"] > TOUCH_INTERVAL:
                self.db.execute("UPDATE devices SET last_seen=? WHERE id=?", (now, row["id"]))
            return Device(row["id"], row["user_id"], row["role"])

    def revoke_device(self, device_id):
        with self.lock:
            return self.db.execute(
                "UPDATE devices SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                (self.clock(), device_id)).rowcount == 1

    def revoke_user(self, user_id):
        if user_id == OWNER_ID:
            raise AccountError("The owner cannot be revoked.")
        with self.lock:
            now = self.clock()
            if self.db.execute("UPDATE users SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                               (now, user_id)).rowcount != 1:
                raise AccountError("That person does not exist or was already revoked.")
            self.db.execute("UPDATE devices SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
                            (now, user_id))
            self.db.execute("UPDATE codes SET used_at=? WHERE user_id=? AND used_at IS NULL",
                            (now, user_id))
            self.db.execute("DELETE FROM links WHERE user_id=?", (user_id,))

    def new_admin_session(self, email):
        """A secret for the owner's admin cookie, after a Google sign-in."""
        secret = secrets.token_urlsafe(32)
        now = self.clock()
        with self.lock:
            self.db.execute("DELETE FROM admin_sessions WHERE expires_at<=?", (now,))
            self.db.execute(
                "INSERT INTO admin_sessions(hash, email, created_at, expires_at) VALUES(?,?,?,?)",
                (digest(secret), email, now, now + ADMIN_SESSION_TTL))
        return secret

    def admin_session(self, secret):
        """The email an admin cookie was issued to, or None when unknown or expired."""
        if not isinstance(secret, str) or not secret:
            return None
        with self.lock:
            row = self.db.execute(
                "SELECT email FROM admin_sessions WHERE hash=? AND expires_at>?",
                (digest(secret), self.clock())).fetchone()
        return row["email"] if row else None

    def end_admin_session(self, secret):
        if isinstance(secret, str) and secret:
            with self.lock:
                self.db.execute("DELETE FROM admin_sessions WHERE hash=?", (digest(secret),))

    def delete_user(self, user_id):
        if user_id == OWNER_ID:
            raise AccountError("The owner cannot be deleted.")
        with self.lock:
            if self.db.execute("DELETE FROM users WHERE id=?", (user_id,)).rowcount != 1:
                raise AccountError("That person does not exist.")

    def device_ids(self, user_id):
        with self.lock:
            return [r["id"] for r in self.db.execute(
                "SELECT id FROM devices WHERE user_id=?", (user_id,))]

    def record_answer(self, user_id):
        with self.lock:
            self.db.execute(
                "INSERT INTO usage(user_id, day, answers) VALUES(?,?,1) "
                "ON CONFLICT(user_id, day) DO UPDATE SET answers = answers + 1",
                (user_id, self._day()))
            self.db.execute("UPDATE users SET answers_total = answers_total + 1 WHERE id=?",
                            (user_id,))

    def usage(self, user_id):
        with self.lock:
            today = self.db.execute("SELECT answers FROM usage WHERE user_id=? AND day=?",
                                    (user_id, self._day())).fetchone()
            total = self.db.execute("SELECT answers_total FROM users WHERE id=?",
                                    (user_id,)).fetchone()
        return (today["answers"] if today else 0, total["answers_total"] if total else 0)

    def list_users(self):
        with self.lock:
            users = []
            for row in self.db.execute(
                    "SELECT id, name, created_at, revoked_at, answers_total FROM users "
                    "ORDER BY created_at"):
                devices = [{
                    "id": d["id"], "role": d["role"], "created_at": d["created_at"],
                    "last_seen": d["last_seen"], "revoked": d["revoked_at"] is not None,
                } for d in self.db.execute(
                    "SELECT id, role, created_at, last_seen, revoked_at FROM devices "
                    "WHERE user_id=? ORDER BY created_at", (row["id"],))]
                users.append({
                    "id": row["id"], "name": row["name"], "created_at": row["created_at"],
                    "revoked": row["revoked_at"] is not None, "is_owner": row["id"] == OWNER_ID,
                    "devices": devices, "answers_today": self.usage(row["id"])[0],
                    "answers_total": row["answers_total"],
                })
            return users
