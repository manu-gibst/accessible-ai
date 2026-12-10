# Multi-user hosting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the owner invite friends and family; each gets a private workspace on the same Contabo server and uses the app at the same time as everyone else.

**Architecture:** Per-person state moves out of `Application` into a `Workspace` object. A SQLite `AccountStore` holds people, phones (device cookies), invite and pairing codes, and answer counts. The WebSocket handshake decides which workspace a connection belongs to; nothing in a message can name another workspace. The owner keeps using the master token and gets an `/admin` page.

**Tech Stack:** Python 3.14, `websockets` 16.1.1 (`process_request` and `process_response` hooks), stdlib `sqlite3`, vanilla HTML/JS for `/join` and `/admin`, the existing Next.js UI in `web-ui/`, the Cloudflare Worker in `deploy/`.

Spec: `docs/superpowers/specs/2026-12-10-multi-user-design.md`. Branch: `feature/multi-user` (in worktree `.claude/worktrees/contabo-hosting`).

## Global Constraints

- Never log, persist or print image bytes, answers, tokens, cookies, invite or pairing codes. Logs may carry random workspace and device ids, never names.
- Invite, pairing and device secrets are stored only as SHA-256 hashes.
- Never create or publish claude.ai Artifacts.
- Do not deploy the Worker, change DNS, restart the Contabo service, or run `scripts/host_cloudflare.py` without the owner's explicit approval (Task 9 gates).
- Never push to main or master, force-push, or merge.
- Python tests run with `PY=/c/Users/nuras/CS_Projects/accessible-ai/.venv/Scripts/python.exe`; full suite: `$PY -m unittest discover -s tests -t .`. Web tests: `cd web-ui && npm test`; Worker tests: `cd deploy && node --test`.
- Commit trailer on every commit:
  `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_01YGeQVSjzEwkuCrUB8xZKdF`
- Commit only your own files; do not `git add -A`.

## Spec amendments decided while planning

1. **Origin check applies to cookie-authenticated connections only.** A cookie is sent automatically by the browser (so a hostile site could ride it); the master token in a URL is not. Cookie connections must send `Origin` equal to the configured public origin, else 403. Master-token connections are not Origin-checked (the owner's LAN and scripts keep working).
2. **No QR code** on the admin page. The invite link has a Copy button; the owner sends it by WhatsApp or similar. (Avoids a vendored library.)
3. **Legacy single-user mode stays.** Without `--hosted`, the PC app runs as before: no accounts, one workspace, `?token=` auth. All new multi-user behaviour is active only when an `AccountStore` is supplied (hosted).

## Pinned protocol (all tasks depend on these exact shapes)

Cookie: `__Host-aai=<secret>`; `Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=15552000`.

Handshake `GET /ws` query parameters and results:

| Query | Credential | Result |
|---|---|---|
| `?preview=1` | cookie device with role `viewer`, or master token | viewer connection for that workspace |
| (none) | cookie device with role `camera`, or master token | camera-phone connection (must send `camera_register`) |
| `?admin=1&token=<master>` | master token only | admin connection |
| `?join=<code>` | none (the code is the credential) | redeems the code, sets the cookie on the 101 response, sends `{"type":"joined","role":"viewer"\|"camera"}`, closes 1000. Bad/used/expired code: HTTP 410 body `This link has expired or was already used.\n` |

Failures: no/unknown/revoked credential → 401 `Unauthorized\n`; cookie with missing or wrong `Origin` → 403 `Forbidden\n`; a viewer cookie without `preview=1`, or a camera cookie with it → 403.

New messages:
- viewer → server `{"type":"pairing_request"}`; reply `{"type":"pairing_link","path":"/pair/<code>","expires_in":600}`, or `{"type":"error","message":"Pairing needs the hosted server."}` in legacy mode.
- admin → server: `admin_list`, `admin_create_user {name}`, `admin_new_invite {user_id}`, `admin_revoke_device {device_id}`, `admin_revoke_user {user_id}`, `admin_delete_user {user_id}`.
- server → admin: `{"type":"admin_users","users":[{"id","name","created_at","revoked":bool,"is_owner":bool,"devices":[{"id","role","created_at","last_seen","revoked":bool}],"answers_today","answers_total","photos","bytes"}]}` (pushed after every successful mutation and on `admin_list`); `{"type":"admin_invite","user_id","name","path":"/join/<code>","expires_in":604800}`; `{"type":"error","message"}` for failures.
- A revoked device's live sockets are closed with code 1008 and reason `Access was removed.`
- Busy message (global AI limit): `The server is busy. Try again in a moment.`

Pages: `/join/<code>` and `/pair/<code>` serve `join.html`; `/admin` serves `admin.html` (both static, in `accessible_ai/web/`, also served by the Worker).

## File structure

| File | Responsibility |
|---|---|
| `accessible_ai/accounts.py` (new) | `AccountStore`, `Device`, `AccountError`; all SQLite and hashing |
| `accessible_ai/workspace.py` (new) | `Workspace`: one person's state and message handling |
| `accessible_ai/server.py` | `Application`: handshake/identity, workspace registry, shared services, admin, share lookup, limits |
| `accessible_ai/migrate.py` (new) | `migrate_owner_data(data_dir)` |
| `accessible_ai/__main__.py` | wires `AccountStore` and workspace paths in hosted mode |
| `accessible_ai/web/join.html`, `admin.html` (new) | vanilla pages |
| `web-ui/…`, `accessible_ai/web/phone-camera.html` | wearable removal, pairing UI, access-removed message |
| `deploy/worker.mjs`, `deploy/worker.test.mjs`, `deploy/wrangler.jsonc` | cookie pass-through, `/join` `/pair` `/admin` routes |
| `tests/test_accounts.py`, `tests/test_isolation.py`, `tests/test_admin.py`, `tests/test_migrate.py` (new) | tests |

## Waves (for parallel agents)

- **Wave 1 (disjoint files):** Task 1 (accounts) ‖ Task 2 (remove wearable).
- **Wave 2:** Task 3 (extract `Workspace`), after Task 2.
- **Wave 3 (disjoint files):** Task 4 (server identity/join/admin) after Tasks 1 and 3 ‖ Task 5 (web pages and app UI) ‖ Task 6 (Worker). Tasks 5 and 6 depend only on the pinned protocol above.
- **Wave 4:** Task 7 (migration and wiring), then Task 8 (two-person integration tests and full verification).
- **Task 9:** rollout, run by the owner's session with approvals.

---

### Task 1: AccountStore

**Files:**
- Create: `accessible_ai/accounts.py`
- Test: `tests/test_accounts.py`

**Interfaces:**
- Produces:
  - `OWNER_ID = "owner"`, `INVITE_TTL = 604800`, `PAIRING_TTL = 600`
  - `class AccountError(ValueError)`
  - `@dataclass(frozen=True) class Device: id: str; user_id: str; role: str`
  - `AccountStore(path, clock=time.time)` with: `create_user(name) -> dict`, `list_users() -> list[dict]`, `new_invite(user_id) -> str`, `new_pairing(user_id) -> str`, `redeem(secret) -> tuple[str, Device]` (device secret, device), `authenticate(secret) -> Device | None`, `revoke_device(device_id) -> bool`, `revoke_user(user_id)`, `delete_user(user_id)`, `device_ids(user_id) -> list[str]`, `record_answer(user_id)`, `usage(user_id) -> tuple[int, int]` (today, total), `user_ids() -> list[str]`, `close()`.

- [ ] **Step 1: Write the failing tests** — `tests/test_accounts.py`

```python
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from accessible_ai.accounts import (
    OWNER_ID, INVITE_TTL, PAIRING_TTL, AccountError, AccountStore,
)


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class AccountStoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.path = Path(self.folder.name) / "accounts.db"
        self.store = AccountStore(self.path, clock=self.clock)

    def tearDown(self):
        self.store.close()
        self.folder.cleanup()

    def test_owner_exists_and_cannot_be_revoked_or_deleted(self):
        self.assertIn(OWNER_ID, self.store.user_ids())
        with self.assertRaises(AccountError):
            self.store.revoke_user(OWNER_ID)
        with self.assertRaises(AccountError):
            self.store.delete_user(OWNER_ID)

    def test_create_user_validates_the_name(self):
        for bad in ("", "   ", "x" * 41, "a\nb"):
            with self.assertRaises(AccountError, msg=repr(bad)):
                self.store.create_user(bad)
        user = self.store.create_user("  Amina  ")
        self.assertEqual(user["name"], "Amina")
        self.assertEqual(len(user["id"]), 12)

    def test_invite_redeems_once_and_makes_a_viewer_device(self):
        user = self.store.create_user("Amina")
        invite = self.store.new_invite(user["id"])
        secret, device = self.store.redeem(invite)
        self.assertEqual((device.user_id, device.role), (user["id"], "viewer"))
        self.assertEqual(self.store.authenticate(secret), device)
        with self.assertRaises(AccountError):
            self.store.redeem(invite)

    def test_pairing_makes_a_camera_device_for_the_same_user(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_pairing(user["id"]))
        self.assertEqual((device.user_id, device.role), (user["id"], "camera"))

    def test_codes_expire(self):
        user = self.store.create_user("Amina")
        invite = self.store.new_invite(user["id"])
        pairing = self.store.new_pairing(user["id"])
        self.clock.now += PAIRING_TTL + 1
        with self.assertRaises(AccountError):
            self.store.redeem(pairing)
        self.store.redeem(invite)  # an invite lasts 7 days
        late = self.store.new_invite(user["id"])
        self.clock.now += INVITE_TTL + 1
        with self.assertRaises(AccountError):
            self.store.redeem(late)

    def test_secrets_are_stored_only_as_hashes(self):
        user = self.store.create_user("Amina")
        invite = self.store.new_invite(user["id"])
        secret, _ = self.store.redeem(invite)
        self.store.close()
        raw = self.path.read_bytes()
        for plain in (invite, secret):
            self.assertNotIn(plain.encode(), raw)
        wal = Path(str(self.path) + "-wal")
        if wal.exists():
            for plain in (invite, secret):
                self.assertNotIn(plain.encode(), wal.read_bytes())
        self.store = AccountStore(self.path, clock=self.clock)

    def test_unknown_or_empty_secrets_do_not_authenticate(self):
        self.assertIsNone(self.store.authenticate(""))
        self.assertIsNone(self.store.authenticate("nope"))

    def test_revoking_a_device_stops_it_only(self):
        user = self.store.create_user("Amina")
        first, a = self.store.redeem(self.store.new_invite(user["id"]))
        second, b = self.store.redeem(self.store.new_invite(user["id"]))
        self.assertTrue(self.store.revoke_device(a.id))
        self.assertIsNone(self.store.authenticate(first))
        self.assertEqual(self.store.authenticate(second), b)

    def test_revoking_a_user_stops_all_devices_and_codes(self):
        user = self.store.create_user("Amina")
        secret, _ = self.store.redeem(self.store.new_invite(user["id"]))
        spare = self.store.new_invite(user["id"])
        self.store.revoke_user(user["id"])
        self.assertIsNone(self.store.authenticate(secret))
        with self.assertRaises(AccountError):
            self.store.redeem(spare)

    def test_delete_user_removes_everything(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_invite(user["id"]))
        self.store.delete_user(user["id"])
        self.assertIsNone(self.store.authenticate(secret))
        self.assertNotIn(user["id"], self.store.user_ids())
        self.assertEqual(self.store.device_ids(user["id"]), [])

    def test_idle_devices_stop_working_after_180_days(self):
        user = self.store.create_user("Amina")
        secret, _ = self.store.redeem(self.store.new_invite(user["id"]))
        self.clock.now += 180 * 86400 + 1
        self.assertIsNone(self.store.authenticate(secret))

    def test_authenticate_keeps_a_device_alive(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_invite(user["id"]))
        for _ in range(4):
            self.clock.now += 100 * 86400
            self.assertEqual(self.store.authenticate(secret), device)

    def test_usage_counts_today_and_total(self):
        user = self.store.create_user("Amina")
        self.store.record_answer(user["id"])
        self.store.record_answer(user["id"])
        self.clock.now += 86400
        self.store.record_answer(user["id"])
        self.assertEqual(self.store.usage(user["id"]), (1, 3))

    def test_list_users_shows_devices_and_usage(self):
        user = self.store.create_user("Amina")
        _, device = self.store.redeem(self.store.new_invite(user["id"]))
        self.store.record_answer(user["id"])
        listed = {item["id"]: item for item in self.store.list_users()}
        entry = listed[user["id"]]
        self.assertEqual(entry["name"], "Amina")
        self.assertEqual([d["id"] for d in entry["devices"]], [device.id])
        self.assertEqual((entry["answers_today"], entry["answers_total"]), (1, 1))
        self.assertTrue(listed[OWNER_ID]["is_owner"])

    def test_a_corrupt_database_refuses_to_open(self):
        self.store.close()
        self.path.write_bytes(b"this is not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            AccountStore(self.path)
        self.store = AccountStore(Path(self.folder.name) / "other.db")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run, expect failure**

Run: `$PY -m unittest tests.test_accounts -v`
Expected: `ModuleNotFoundError: No module named 'accessible_ai.accounts'`.

- [ ] **Step 3: Implement** — `accessible_ai/accounts.py`

```python
"""People, phones and one-time codes for the hosted app. Secrets are stored only as hashes."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

OWNER_ID = "owner"
INVITE_TTL = 7 * 24 * 3600
PAIRING_TTL = 600
DEVICE_IDLE_LIMIT = 180 * 24 * 3600
TOUCH_INTERVAL = 600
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
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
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

    def _new_code(self, kind, user_id, ttl):
        with self.lock:
            self._active_user(user_id)
            secret = secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO codes(hash, kind, user_id, expires_at) VALUES(?,?,?,?)",
                            (digest(secret), kind, user_id, self.clock() + ttl))
            return secret

    def new_invite(self, user_id):
        return self._new_code("invite", user_id, INVITE_TTL)

    def new_pairing(self, user_id):
        return self._new_code("pair", user_id, PAIRING_TTL)

    def redeem(self, secret):
        """Use a one-time code. Returns (device secret, Device). Raises AccountError."""
        failure = AccountError("This link has expired or was already used.")
        if not isinstance(secret, str) or not secret:
            raise failure
        now = self.clock()
        with self.lock:
            row = self.db.execute("SELECT kind, user_id FROM codes WHERE hash=?",
                                  (digest(secret),)).fetchone()
            if row is None:
                raise failure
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
```

- [ ] **Step 4: Run, expect pass**

Run: `$PY -m unittest tests.test_accounts -v`
Expected: 14 tests OK. If `test_a_corrupt_database_refuses_to_open` raises `OperationalError` instead of `DatabaseError`, that is a subclass — it still passes; if no error is raised, open the store and run `self.db.execute("SELECT count(*) FROM users")` inside `__init__` before `executescript` (it already runs `PRAGMA journal_mode`, which fails on a non-database file).

- [ ] **Step 5: Commit**

```bash
git add accessible_ai/accounts.py tests/test_accounts.py
git commit -m "Add AccountStore: people, devices, one-time codes, usage"
```
(add the trailer from Global Constraints)

---

### Task 2: Remove the wearable

**Files:**
- Modify: `accessible_ai/server.py`, `accessible_ai/__main__.py`, `tests/test_server.py`, `deploy/cloud-fallback.mjs` (only if it has wearable handling; if it only speaks the same protocol, leave it), `web-ui/components/*.tsx`, `web-ui/lib/{backend,camera-sources,types}.ts`, `accessible_ai/web/{classic.html,phone-camera.html}`, `README.md`, `AGENTS.md`, `.gitignore`, `deploy/contabo/README.md`
- Delete: `firmware/`, `scripts/camera_usb_dashboard.py`, `scripts/camera_wifi_dashboard.py`, `docs/soldered-usb-wearable.md`, `docs/temporary-usb-enclosure.md`, `docs/usb-wearable-layout.svg`, `.claude/skills/wearable-camera-resources/` and `.claude/skills/esp32-firmware-engineer/` if they exist in the repo (check `git ls-files`; the second is gitignored, skip it)
- Rebuild: `accessible_ai/web/_next` via `cd web-ui && npm run build`

**Interfaces:**
- Produces: a server where every non-viewer connection must send `camera_register` with `source: "phone"` as its first meaningful message; `stream_subscribe` accepts only `source: "phone"`; there is no `capture_photo`, no `stream_clients`, no `camera_clients`, no `manual_camera_submit`, no `staged` wearable flow except the phone path.

**Server edits (`accessible_ai/server.py`):**
- Delete `self.stream_clients`, `self.camera_clients` and every use. `stream_control()` keeps only the phone half. The `connection()` branch that adds a non-viewer to `camera_clients` is replaced by: a non-viewer is held in a local variable `registered = False`; any message other than `camera_register` from a non-viewer before registration raises `ValueError("Register as the phone camera first.")`.
- `stream_subscribe`: `source` must be `"phone"` (default `"phone"`); `"wearable"` raises `ValueError("Unknown camera source.")`.
- `stream_frame`: only from a registered phone; drop the wearable branch of `from_phone`.
- Delete the `capture_photo` branch.
- Keep `stage_camera`, `StagedPhoto`, `submit_camera`, `discard_camera`: the phone's captured photo still goes through staging. The `image` handling for non-viewers: a registered phone's `image` message is always staged (remove the `manual_camera_submit` flag and the `--manual-camera-submit` CLI option; staging is now unconditional for phone uploads). Update `deploy/contabo/accessible-ai.service` `ExecStart` to drop `--manual-camera-submit` and update `tests/test_deploy_contabo.py` accordingly.
- `live` outline check: `source` is `"phone"` or `"device"` only.

**Web edits:** remove the `wearable` value from `CameraSourceOption`/`StreamSource`/`camera-sources.ts` labels and the "Press the wearable button" strings in `CameraPreviewView.tsx`; the default source becomes `'paired-phone'`; saved preference `'wearable'` in localStorage maps to `'paired-phone'` (see `camera-sources.ts:44-49`). In `classic.html` remove the wearable option and strings.

- [ ] **Step 1:** In `tests/test_server.py`, delete tests that exercise the wearable role (`capture_photo`, wearable stream, unregistered camera). Run `grep -n "wearable\|capture_photo\|camera_clients\|stream_clients\|manual_camera_submit" tests/test_server.py` to find them. Add these tests first and watch them fail:

```python
    async def test_an_unregistered_camera_connection_cannot_do_anything(self):
        async with connect(self.url) as camera:
            await camera.recv()  # status
            await camera.send(json.dumps({"type": "stream_frame", "data": "AAAA"}))
            reply = json.loads(await camera.recv())
            self.assertEqual(reply["type"], "error")
            self.assertIn("Register", reply["message"])

    async def test_the_wearable_stream_source_is_gone(self):
        async with connect(self.url + "?preview=1") as viewer:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await viewer.send(json.dumps({"type": "stream_subscribe", "source": "wearable",
                                          "enabled": True}))
            reply = json.loads(await viewer.recv())
            self.assertEqual((reply["type"], reply["message"]), ("error", "Unknown camera source."))

    async def test_capture_photo_is_gone(self):
        async with connect(self.url) as camera:
            await camera.recv()
            await camera.send(json.dumps({"type": "capture_photo", "data": "AAAA"}))
            reply = json.loads(await camera.recv())
            self.assertEqual(reply["type"], "error")
```
Note the registration message for the phone is `{"type":"camera_register","source":"phone"}`; existing tests that stage a camera photo must register first.

- [ ] **Step 2:** Run `$PY -m unittest tests.test_server -v`; the new tests fail.
- [ ] **Step 3:** Make the server edits; update the remaining tests to register as a phone before sending `image`.
- [ ] **Step 4:** Run `$PY -m unittest discover -s tests -t .`; expected all pass (skipped e2e files are not collected: they are named `e2e_*.py`).
- [ ] **Step 5:** `git rm -r firmware scripts/camera_usb_dashboard.py scripts/camera_wifi_dashboard.py docs/soldered-usb-wearable.md docs/temporary-usb-enclosure.md docs/usb-wearable-layout.svg`; remove wearable and XIAO paragraphs from `README.md`, `AGENTS.md` (project skills list, firmware sections), `deploy/contabo/README.md`; `grep -rni "xiao\|wearable\|firmware" README.md AGENTS.md deploy/contabo/README.md accessible_ai web-ui/components web-ui/lib` must return nothing (old specs/plans under `docs/superpowers/` are history and stay).
- [ ] **Step 6:** `cd web-ui && npm run typecheck && npm test && npm run build`; `git status` must show the rebuilt `accessible_ai/web/_next` files.
- [ ] **Step 7:** Commit: `git add -A -- accessible_ai web-ui README.md AGENTS.md deploy docs scripts firmware tests .gitignore && git commit -m "Remove the XIAO wearable; phone is the only camera"` (with trailer). Before `git add`, run `git status --short` and confirm only the files above changed.

---

### Task 3: Extract `Workspace` from `Application` (no behaviour change)

**Files:**
- Create: `accessible_ai/workspace.py`
- Modify: `accessible_ai/server.py`, `accessible_ai/__main__.py`, `tests/test_server.py`
- Test: existing suite must stay green; add `tests/test_workspace.py`

**Interfaces:**
- Consumes: Task 2's server.
- Produces:
  - `Workspace(app, user_id, state, photos, knowledge)` with attributes `user_id`, `state`, `photos`, `knowledge`, `job`, `staged_photo`, `active_camera_request`, `capture_id`, `viewers` (set), `phones` (set), `phone_stream_clients` (set), `live_busy` (set), `clients` (set, all sockets of this person, for status broadcast), `page_check_tasks`, `whatsapp_tasks`.
  - `async Workspace.connection(websocket, connection_id, is_viewer)`: the existing `Application.connection` body, unchanged in behaviour (including the log lines, with `user=<user_id>` added).
  - `Workspace.begin_request() -> bool`: raises `ValueError(BUSY)` if the app's global AI limit is full, returns `False` if this workspace is already generating.
  - `Application.workspace(user_id) -> Workspace`; `Application.owner` is `workspace("owner")`; `Application.connection(websocket)` resolves the workspace and calls `workspace.connection(...)`.
  - `BUSY = "The server is busy. Try again in a moment."`, `MAX_AI_REQUESTS = 4`, `MAX_LIVE_CHECKS = 2` in `server.py`.
  - `Application.reserve_ai_slot() -> bool`, `release_ai_slot()`.

**What moves (rename `self.` to the workspace, and shared services go through `self.app.`):**

| Was on `Application` | Now |
|---|---|
| `state`, `photos`, `knowledge`, `job`, `staged_photo`, `active_camera_request`, `capture_id`, `last_snapshot`, `page_check_tasks`, `live_busy` | `Workspace` attributes |
| `clients`, `preview_clients` (→ `viewers`), `phone_clients` (→ `phones`), `phone_stream_clients` | `Workspace` sets |
| `submit`, `generate`, `generate_gallery`, `answer_chat`, `broadcast_gallery`, `stream_control`, `camera_presence`, `stage_camera`, `staged_preview_message`, `start_live_check`, `run_live_check`, `run_page_check`, `send_staged_preview`, `broadcast_preview_message`, `publish_preview`, `publish_now`, `status_clients`, `send_status`, `schedule_whatsapp`, `deliver_whatsapp` | `Workspace` methods |
| `provider`, `selector`, `chat_provider`, `prompt`, `token`, `whatsapp`, `share_origin`, `page_checker`, `live_checker`, `capture`, `connection_ids` | stay on `Application`; the workspace reads them as `self.app.<name>` |
| `publish()` loop | stays on `Application` and iterates `self.workspaces.values()`, doing for each what it did before |
| `normalize_image`, `preview_jpeg`, `StagedPhoto` | stay in `server.py`; `workspace.py` imports them lazily inside methods, or they move to a new `accessible_ai/images.py` that both import (preferred, avoids a cycle: move them there, and re-export from `server.py` so existing imports keep working) |

**Compatibility:** `Application(state, provider, ..., photos=..., knowledge=...)` keeps its current signature and builds the owner `Workspace` from those arguments. New optional arguments: `accounts=None`, `workspace_factory=None`, `public_url=None` (used in Task 4). When `accounts is None` every authorised connection uses the owner workspace (today's behaviour). `Application.workspace(user_id)` returns the owner for `"owner"`, otherwise `workspace_factory(user_id)` cached in `self.workspaces`; with no factory it raises `KeyError`.

**WhatsApp rule (owner only):** `Workspace.schedule_whatsapp` returns immediately unless `self.user_id == "owner"`. The `whatsapp_config` message for a non-owner replies `{"type":"whatsapp_config","available":false,"numbers":[]}`; `whatsapp_set` for a non-owner raises `ValueError("WhatsApp is only available to the owner.")`. `provider_set` for a non-owner raises `ValueError("Provider switching is only available to the owner.")`.

**Global AI limit:** replace the three `self.state.begin()` call sites (`submit`, `gallery_like`, `submit_camera`) with `self.begin_request()`; `generate()` gets a `finally: self.app.release_ai_slot()`. `begin_request`:

```python
def begin_request(self):
    if not self.app.reserve_ai_slot():
        raise ValueError(BUSY)
    if not self.state.begin():
        self.app.release_ai_slot()
        return False
    return True
```
`submit()` (the old synchronous entry used by the PC desktop trigger) returns `False` for both cases.

- [ ] **Step 1: Write `tests/test_workspace.py`**

```python
import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.server import Application, BUSY, MAX_AI_REQUESTS
from accessible_ai.state import ResponseState


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.provider = AsyncMock()
        self.provider.generate.return_value = "answer"
        self.app = Application(ResponseState(), self.provider)
        self.workspace = self.app.workspace("owner")

    async def test_legacy_application_owns_one_owner_workspace(self):
        self.assertIs(self.app.owner, self.workspace)
        self.assertIs(self.workspace.state, self.app.owner.state)
        with self.assertRaises(KeyError):
            self.app.workspace("someone-else")

    async def test_global_limit_returns_busy_instead_of_queueing(self):
        for _ in range(MAX_AI_REQUESTS):
            self.assertTrue(self.app.reserve_ai_slot())
        with self.assertRaises(ValueError) as caught:
            self.workspace.begin_request()
        self.assertEqual(str(caught.exception), BUSY)
        self.assertFalse(self.workspace.state.snapshot()["phase"] == "generating")
        self.app.release_ai_slot()
        self.assertTrue(self.workspace.begin_request())

    async def test_a_second_request_in_the_same_workspace_is_refused_and_frees_its_slot(self):
        self.assertTrue(self.workspace.begin_request())
        before = self.app.ai_running
        self.assertFalse(self.workspace.begin_request())
        self.assertEqual(self.app.ai_running, before)

    async def test_non_owner_cannot_use_whatsapp(self):
        other = self.app.add_workspace_for_tests("u1")
        other.schedule_whatsapp("answer", b"png")  # must be a silent no-op
        self.assertEqual(len(other.whatsapp_tasks), 0)
```
(`add_workspace_for_tests(user_id)` is a small test helper on `Application` that builds a `Workspace` with a fresh `ResponseState`, no photos and an empty `KnowledgeBase`; name it exactly that and document it as test-only in its docstring.)

- [ ] **Step 2:** Run `$PY -m unittest tests.test_workspace -v`; expect `AttributeError: ... has no attribute 'workspace'`.
- [ ] **Step 3:** Do the refactor following the table. Work in this order so tests catch mistakes early: create `images.py`; create `Workspace` with the moved methods (mechanical `sed`-style renames only); make `Application.connection` thin; fix imports.
- [ ] **Step 4:** In `tests/test_server.py` replace `self.app.state`/`.job`/`.staged_photo`/`.phone_clients`/`.preview_clients`/... with `self.workspace.<name>` where `self.workspace = self.app.workspace("owner")` is set in `asyncSetUp` (old names `phone_clients`→`phones`, `preview_clients`→`viewers`). Do not change any assertion about behaviour.
- [ ] **Step 5:** Run `$PY -m unittest discover -s tests -t .`; everything passes, including the new file.
- [ ] **Step 6:** Commit: `git add accessible_ai tests && git commit -m "Move per-person state from Application into Workspace"` (with trailer).

---

### Task 4: Identity, join/pair, admin, usage (server)

**Files:**
- Modify: `accessible_ai/server.py`
- Test: `tests/test_isolation.py`, `tests/test_admin.py` (new)

**Interfaces:**
- Consumes: Task 1 `AccountStore`/`Device`; Task 3 `Application.workspace`, `Workspace`.
- Produces: the protocol pinned above. Additional `Application` members: `identity_of(request) -> Identity | Response`, `admin_connection(websocket)`, `device_sockets` (`dict[str, set]`), `close_device(device_id)`, `record_answer(user_id)` (called from `Workspace.generate` on every completed or failed request), `COOKIE = "__Host-aai"`.

```python
@dataclass(frozen=True)
class Identity:
    user_id: str
    device_id: str | None   # None for the master token
    role: str               # "viewer" | "camera" | "any" (master token) | "admin"
    admin: bool = False
```

**Handshake (replaces `Application.is_authorized` and the `/ws` branch of `http_request`):**

```python
def identify(self, request):
    """Return an Identity, or an HTTP error Response."""
    query = parse_qs(urlsplit(request.path).query)
    if self.accounts is None:                       # legacy single-user mode
        return (Identity("owner", None, "any") if self.is_authorized(request)
                else UNAUTHORIZED)
    if self.is_authorized(request):                 # master token
        if (query.get("admin") or [""])[0] == "1":
            return Identity("owner", None, "admin", admin=True)
        return Identity("owner", None, "any")
    secret = cookie_value(request.headers.get("Cookie", ""), COOKIE)
    device = self.accounts.authenticate(secret) if secret else None
    if device is None:
        return UNAUTHORIZED
    origin = request.headers.get("Origin", "")
    if not self.public_origin or origin != self.public_origin:
        return FORBIDDEN
    is_viewer = (query.get("preview") or [""])[0] == "1"
    if (device.role == "viewer") != is_viewer:
        return FORBIDDEN
    return Identity(device.user_id, device.id, device.role)
```
`self.public_origin` is `scheme://host[:port]` of `--public-url` (no trailing slash). Responses are built with `connection.respond(...)`, so `identify` takes `connection` too; shown here as constants for brevity.

`cookie_value(header, name)` uses `http.cookies.SimpleCookie` inside `try/except CookieError` and returns `""` on any problem.

**Join:** in `http_request`, if the path is `/ws` and the query has `join=<code>`: call `self.accounts.redeem(code)`; on `AccountError` respond `410` with the pinned body; on success remember `(device_secret, device)` on the connection (`connection.aai_join = (...)`), return `None` so the upgrade proceeds. A `process_response(connection, request, response)` hook, registered in `Application.run` via `serve(..., process_response=self.http_response)`, appends `Set-Cookie` when `connection.aai_join` is set:

```python
def http_response(self, connection, request, response):
    join = getattr(connection, "aai_join", None)
    if join is not None:
        response.headers["Set-Cookie"] = (
            f"{COOKIE}={join[0]}; Max-Age=15552000; Path=/; Secure; HttpOnly; SameSite=Strict")
```
In `Application.connection`, a connection with `aai_join` sends `{"type":"joined","role":device.role}` and closes 1000 without joining any workspace. No Origin check for join (the code is the credential and nothing is read).

Tests use plain `ws://` and cannot verify `Secure` over TLS; assert the header string contains each attribute.

**Per-connection routing in `Application.connection`:**
1. `identity = connection.aai_identity` (set by `http_request` after `identify`), unless `aai_join`.
2. `identity.admin` → `await self.admin_connection(websocket)`.
3. `workspace = self.workspace(identity.user_id)`; register `self.device_sockets[identity.device_id].add(websocket)` when not None; `finally` removes it.
4. `is_viewer = (query preview == "1")`; `await workspace.connection(websocket, connection_id, is_viewer)`.

**`pairing_request`:** handled inside `Workspace.connection` for viewers: `self.app.new_pairing(self.user_id)` returns the code or raises `ValueError("Pairing needs the hosted server.")` when `accounts is None`.

**Revocation closes sockets:** `close_device(device_id)` closes each socket with `await sock.close(1008, "Access was removed.")`. `admin_revoke_user` calls it for every device of the user (`accounts.device_ids`) and then drops the workspace from the registry only on delete.

**Admin messages** (`admin_connection`): loop over `async for raw in websocket`, parse JSON, dispatch. Every mutation then calls `await self.send_admin_users(websocket)`. `admin_create_user` replies with `admin_invite` **and** pushes `admin_users`. `photos` and `bytes` come from `await asyncio.to_thread(folder_stats, workspace_dir)` where `folder_stats(path)` returns `(count of *.jpg excluding *.thumb.jpg, total bytes)`; the admin connection is only usable with the master token so there is no way for an invitee to reach it.

**Share lookup:** replace `self.photos.shared(...)`/`shared_image(...)` in `http_request` with `self.find_share(token)` returning the owning `PhotoStore` or `None`:

```python
def find_share(self, token):
    for user_id in ([OWNER_ID] if self.accounts is None else self.accounts.user_ids()):
        try:
            workspace = self.workspace(user_id)
        except KeyError:
            continue
        if workspace.photos is None:
            continue
        try:
            workspace.photos.shared(token)
            return workspace.photos
        except ValueError:
            continue
    return None
```

**Logging:** the "opened", "registered as phone" and "closed" lines gain `user=<id>`; nothing else changes. Add `LOGGER.info("answer user=%s", user_id)` in `record_answer`.

- [ ] **Step 1: `tests/test_isolation.py`** — the key test. Build helpers that start an `Application` with a real `AccountStore` in a temp dir and a `workspace_factory` returning in-memory workspaces (fresh `ResponseState`, `PhotoStore(tmp/users/<id>/photos)`, `KnowledgeBase(tmp/users/<id>/knowledge.json)`), `public_url="https://manu.example"`, `token="m"*43`, and `serve(app.connection, ..., process_request=app.http_request, process_response=app.http_response)`. Create people A and B, redeem invites through `?join=`, and capture the `Set-Cookie` from the join handshake (`websocket.response.headers["Set-Cookie"]`); later connects send `additional_headers={"Cookie": f"__Host-aai={secret}", "Origin": "https://manu.example"}`.

```python
    async def test_b_never_sees_a_photos_or_broadcasts(self):
        a_viewer = await self.viewer(self.a)
        b_viewer = await self.viewer(self.b)
        a_phone = await self.phone(self.a)
        await a_phone.send(json.dumps({"type": "image", "data": png_b64()}))
        await next_message(a_viewer, "image_preview")          # A sees the staged photo
        await assert_silence(b_viewer)                         # B receives nothing

    async def test_b_cannot_list_fetch_remove_or_send_a_photo(self):
        photo = self.workspace_a.photos.add(normalize_image(image_bytes()))
        b = await self.viewer(self.b)
        await b.send(json.dumps({"type": "gallery_list"}))
        self.assertEqual((await next_message(b, "gallery_list"))["photos"], [])
        for kind in ("gallery_get", "gallery_remove", "gallery_finish"):
            await b.send(json.dumps({"type": kind, "id": photo["id"]}))
            self.assertEqual((await next_message(b, "error"))["type"], "error")
        await b.send(json.dumps({"type": "gallery_like", "ids": [photo["id"]], "prompt": ""}))
        self.assertEqual((await next_message(b, "error"))["type"], "error")
        self.assertEqual(self.workspace_a.photos.get(photo["id"])["state"], "Pending")

    async def test_knowledge_bases_are_separate(self): ...
    async def test_capture_request_goes_only_to_the_same_persons_phone(self): ...
    async def test_each_person_has_their_own_status_and_ai_slot(self): ...
```
Write the three remaining tests in the same style (their assertions are given by their names: B's `knowledge_status` shows zero documents after A uploads one; a `capture_request` from A's viewer reaches A's phone and `assert_silence(b_phone)`; A generating does not change B's `status.phase`, and B can start its own request while A's runs).

Handshake tests (same file):

```python
    async def test_missing_unknown_or_revoked_cookie_is_401(self): ...
    async def test_cookie_without_origin_or_with_wrong_origin_is_403(self): ...
    async def test_viewer_cookie_needs_preview_and_camera_cookie_forbids_it(self): ...
    async def test_master_token_still_works_without_origin(self): ...
    async def test_invite_redeems_once_over_websocket_and_sets_cookie_attributes(self):
        invite = self.accounts.new_invite(self.a["id"])
        async with connect(f"{self.base}?join={invite}") as ws:
            self.assertEqual(json.loads(await ws.recv()), {"type": "joined", "role": "viewer"})
            cookie = ws.response.headers["Set-Cookie"]
        for part in ("__Host-aai=", "Secure", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age="):
            self.assertIn(part, cookie)
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(f"{self.base}?join={invite}"):
                pass
        self.assertEqual(caught.exception.response.status_code, 410)

    async def test_a_plain_get_of_the_join_page_does_not_consume_the_invite(self):
        invite = self.accounts.new_invite(self.a["id"])
        async with httpx.AsyncClient() as client:
            page = await client.get(f"http://127.0.0.1:{self.port}/join/{invite}")
        self.assertEqual(page.status_code, 200)
        self.accounts.redeem(invite)  # still valid

    async def test_revoking_a_device_closes_its_live_socket_with_1008(self): ...
    async def test_share_link_works_for_every_persons_photos_without_credentials(self): ...
    async def test_pairing_request_returns_a_link_that_makes_a_camera_device(self): ...
```

`tests/test_admin.py`: admin connection requires the master token (cookie device → 401/403 on `?admin=1`); `admin_create_user` returns an invite path starting `/join/` whose code redeems; `admin_list` shape and usage counts after `record_answer`; `admin_revoke_user` closes sockets and `authenticate` fails; `admin_delete_user` removes the workspace folder (`shutil.rmtree` of `users/<id>`, only when the id matches `^[0-9a-f]{12}$`) and the registry entry; the owner cannot be revoked or deleted; the admin page never returns photo or answer content (assert no key named `answer`, `data` or `image` anywhere in an `admin_users` payload).

- [ ] **Step 2:** Run both files; fail on missing names.
- [ ] **Step 3:** Implement `identify`, `http_response`, join, pairing, admin, `find_share`, `record_answer`, device-socket registry, folder stats and logging.
- [ ] **Step 4:** Static pages in `http_request`: `/join/<code>` and `/pair/<code>` → `web/join.html` (any code), `/admin` → `web/admin.html`, same headers as the other pages (CSP with `'unsafe-inline'` scripts, `connect-src 'self'`; also allow WebSocket to self, already covered by `'self'`).
- [ ] **Step 5:** Run the full suite; all green. Run it twice to catch ordering flakiness.
- [ ] **Step 6:** Commit: `git add accessible_ai/server.py tests/test_isolation.py tests/test_admin.py && git commit -m "Add per-person identity, invite and pairing links, admin, and usage counts"` (with trailer).

---

### Task 5: Pages and app UI

**Files:**
- Create: `accessible_ai/web/join.html`, `accessible_ai/web/admin.html`
- Modify: `web-ui/lib/backend.ts`, `web-ui/components/SettingsView.tsx`, `web-ui/components/AccessibleAiApp.tsx`, `accessible_ai/web/phone-camera.html`, rebuilt `accessible_ai/web/_next`
- Test: `web-ui/tests/pairing.test.mjs`; Playwright `tests/e2e_multiuser.py` (Task 8)

**Interfaces:**
- Consumes: the pinned protocol only (no dependency on Task 4's code).
- Produces: pages that speak that protocol.

- [ ] **Step 1: `join.html`** — vanilla page. The code is the last path segment; the page never reads `?token=`.

```html
<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>Join Accessible AI</title>
<style>
body{font-family:system-ui,sans-serif;background:#f7f7f7;color:#171717;max-width:520px;margin:0 auto;padding:32px 20px}
button{font:inherit;font-size:1.1rem;padding:14px 22px;border-radius:12px;border:0;background:#1f4fd8;color:#fff;width:100%}
button:disabled{opacity:.6}#msg{margin-top:16px;min-height:1.5em}.bad{color:#b00020}
</style></head><body><main>
<h1 id="title">Join Accessible AI</h1>
<p id="lead">Tap the button to connect this phone. This link works once.</p>
<button id="go" type="button">Open Accessible AI</button>
<p id="msg" role="status" aria-live="polite"></p>
</main>
<script>
(function () {
  var parts = location.pathname.split('/').filter(Boolean);
  var kind = parts[0], code = parts[1] || '';
  var camera = kind === 'pair';
  if (camera) {
    document.getElementById('title').textContent = 'Use this phone as the camera';
    document.getElementById('go').textContent = 'Connect this phone as the camera';
  }
  var msg = document.getElementById('msg'), go = document.getElementById('go');
  function fail(text) { msg.className = 'bad'; msg.textContent = text; go.disabled = true; }
  go.addEventListener('click', function () {
    go.disabled = true; msg.className = ''; msg.textContent = 'Connecting…';
    var scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    var socket = new WebSocket(scheme + '://' + location.host + '/ws?join=' + encodeURIComponent(code));
    var joined = false;
    socket.onmessage = function (event) {
      try { joined = JSON.parse(event.data).type === 'joined'; } catch (e) {}
      if (joined) location.replace(camera ? '/phone-camera.html' : '/');
    };
    socket.onclose = function () {
      if (!joined) fail('This link has expired or was already used. Ask the owner for a new one.');
    };
  });
})();
</script></body></html>
```

- [ ] **Step 2: `admin.html`** — master token prompt (kept in `sessionStorage`), users table, create form, per-person actions. Use `textContent` for every name and id (never `innerHTML` with data). Controls: "Add person" (name field + button) → shows the invite link in a read-only field with a Copy button and the text "Send this link to them; it works once and expires in 7 days"; per person: "New invite link", "Revoke person", "Delete person and data" (each behind `confirm()`), and per device "Revoke". Columns: name, last seen (relative), devices, answers today / total, photos, size. Auto-refresh by reacting to server-pushed `admin_users`. Reconnect with backoff of 2 s on close. Do not display the token and clear it from `sessionStorage` on a 401/403. Page headings use `<h1>`/`<h2>`, buttons are real `<button>`s with text labels, and status changes go to an `aria-live="polite"` region (this app is for blind and low-vision users; the admin page must also be keyboard and screen-reader usable).

- [ ] **Step 3: app pairing UI.** In `web-ui/lib/backend.ts` add to the socket message union `{type:'pairing_link', path:string, expires_in:number}`, a hook-level `pairingLink: string | null` and `requestPairing(): void` that sends `{"type":"pairing_request"}`; on `pairing_link` set `pairingLink = location.origin + message.path`; on an `error` reply to a pairing request (legacy mode) fall back to the old `phoneCameraLink(backendMode)` so the PC app still works. On a close event with code 1008, set a hook-level `accessRemoved = true` and stop reconnecting. In `SettingsView.tsx` replace the "copy camera link" action with "Pair a camera phone": a button that calls `requestPairing()`, then shows the link in a read-only field with Copy, plus the text "Open this link on the camera phone within 10 minutes. It works once." In `AccessibleAiApp.tsx`, when `accessRemoved` is true render a full-screen message "Access was removed. Ask the owner for a new invite." and no controls.

- [ ] **Step 4: `phone-camera.html`.** No `?token=` required: when absent the cookie authenticates. On socket close code 1008, or an `Unauthorized`/403 failure before open (the browser only reports a generic failure, so treat "closed before ever opening" twice in a row), show: "This phone is no longer connected. Ask for a new pairing link." and stop retrying.

- [ ] **Step 5: tests.** `web-ui/tests/pairing.test.mjs`: extract the message reducer for `pairing_link` and the 1008 handling into `web-ui/lib/pairing.ts` (pure functions `applyPairingMessage(state, message)` and `isAccessRemoved(closeEvent)`), and test them with `node --test` (transpile by importing the compiled JS the same way `resize.test.mjs` does; follow that file's pattern). Add a join-page test with `jsdom` only if the repo already has it; otherwise cover `join.html` and `admin.html` in Task 8's Playwright run.

- [ ] **Step 6:** `cd web-ui && npm run typecheck && npm test && npm run build`; commit the pages, source and rebuilt output: `git add accessible_ai/web web-ui && git commit -m "Add join and admin pages and the pairing UI"` (with trailer; run `git status --short` first and add nothing else).

---

### Task 6: Worker

**Files:**
- Modify: `deploy/worker.mjs`, `deploy/worker.test.mjs`, `deploy/wrangler.jsonc` (only if the asset handling needs it)

**Interfaces:**
- Consumes: the pinned protocol; the static pages from Task 5 are served as assets from `accessible_ai/web`.

Changes:
1. `/ws` proxy: stop deleting the `Cookie` header (remove `headers.delete('Cookie')`). `Origin` is already forwarded. The upstream `Set-Cookie` reaches the browser because the Worker returns the upstream `Response` unchanged; keep it that way.
2. Routes: `/join/*` and `/pair/*` serve the asset `/join.html`; `/admin` serves `/admin.html`. Implement with `env.ASSETS.fetch(new Request(new URL('/join.html', request.url), request))` then apply the same security headers the Worker adds to every static response. Check `wrangler.jsonc` `assets.html_handling`: the existing `/phone-camera.html` works, so `/join.html` and `/admin.html` do too if requested by that exact name; if the asset binding answers with a redirect to an extensionless path, set `"html_handling": "none"` and confirm `phone-camera.html` still serves.
3. Update `worker.test.mjs`: the test "proxies the upgrade without buffering or forwarding cookies" becomes "forwards the cookie and the Origin to the app"; add tests: `/join/abc` and `/pair/abc` return the join page body; `/admin` returns the admin page; the app's `Set-Cookie` passes through on a 101; the existing share-page test (Cookie must not be forwarded to `/share/*`) is unchanged.

- [ ] **Step 1:** Write the tests; `cd deploy && node --test` fails.
- [ ] **Step 2:** Implement; all Worker tests pass.
- [ ] **Step 3:** Commit: `git add deploy/worker.mjs deploy/worker.test.mjs deploy/wrangler.jsonc && git commit -m "Worker: pass cookies to the app and serve join, pairing and admin pages"` (with trailer). **Do not deploy** (Task 9).

---

### Task 7: Migration and hosted wiring

**Files:**
- Create: `accessible_ai/migrate.py`, `tests/test_migrate.py`
- Modify: `accessible_ai/__main__.py`, `tests/test_cli.py`, `deploy/contabo/README.md`, `AGENTS.md`, `README.md`

**Interfaces:**
- Consumes: Tasks 1, 3, 4.
- Produces: `migrate_owner_data(data_dir) -> bool` (True if it moved anything); hosted `build_app` creating the `AccountStore` at `<data-dir>/accounts.db`, the owner workspace at `<data-dir>/users/owner/`, and `workspace_factory` for others.

```python
# accessible_ai/migrate.py
import os
from pathlib import Path

LEGACY = ("photos", "knowledge.json")


def migrate_owner_data(data_dir):
    """Move the single-user layout into users/owner/ once. Safe to run on every start."""
    data_dir = Path(data_dir)
    target = data_dir / "users" / "owner"
    if target.exists() or not any((data_dir / name).exists() for name in LEGACY):
        return False
    target.mkdir(parents=True)
    for name in LEGACY:
        source = data_dir / name
        if source.exists():
            os.replace(source, target / name)
    return True
```

- [ ] **Step 1: `tests/test_migrate.py`**
  - moves `photos/` and `knowledge.json` into `users/owner/`, leaves `whatsapp-auth/` and `whatsapp-recipients.json` where they are, returns True;
  - second call returns False and changes nothing;
  - if `users/owner` already exists it never touches `photos/` (no merge, returns False);
  - an empty data dir returns False and creates nothing.
- [ ] **Step 2:** Implement `migrate.py`; tests pass.
- [ ] **Step 3: wiring in `__main__.py`.** `DataPaths` gains `accounts: Path` (`base / "accounts.db"`) and `users: Path` (`base / "users"`). In `build_app` when `options.hosted`: call `migrate_owner_data(options.data_dir)` first; construct `AccountStore(paths.accounts)`; the owner `PhotoStore(users/owner/photos)` and `KnowledgeBase(users/owner/knowledge.json)` go to `Application` as before; pass `accounts=`, `public_url=options.public_url` (required in hosted mode: `check_hosted` raises `ValueError("--hosted needs --public-url (cookie sign-in checks the page's origin).")` when absent) and a `workspace_factory` that builds `Workspace`s under `users/<id>/` (it validates `^[0-9a-f]{12}$` and raises `KeyError` otherwise). Non-hosted PC mode is unchanged (no accounts). The `--photo-dir` and `--knowledge-file` options keep working in non-hosted mode only; in hosted mode passing them is an error.
- [ ] **Step 4: tests in `tests/test_cli.py`:** hosted build creates `accounts.db` and `users/owner/`; hosted without `--public-url` fails with the message above; non-hosted build has `app.accounts is None`; hosted with `--photo-dir` fails.
- [ ] **Step 5:** `deploy/contabo/README.md`: document the new layout (`accounts.db`, `users/<id>/`), the admin page, the invite flow, the rollback (stop the service, move `users/owner/*` back to the data dir root), and add a data-safety note (`/var/lib/accessible-ai` is not backed up). `AGENTS.md`/`README.md`: one paragraph each on accounts and the multi-user rules ("never add a message that takes a user id; identity comes only from the handshake").
- [ ] **Step 6:** Full suite green; commit: `git add accessible_ai tests deploy/contabo/README.md AGENTS.md README.md && git commit -m "Wire accounts into hosted mode and migrate the owner's data"` (with trailer).

---

### Task 8: Two-person integration and full verification

**Files:**
- Create: `tests/e2e_multiuser.py` (Playwright, like `tests/e2e_hosted.py`, runnable against a local hosted server in demo mode)
- Modify: `tests/e2e_hosted.py` only if it assumes `?token=`-only flows that Task 5 changed

- [ ] **Step 1:** `tests/e2e_multiuser.py` starts `python -m accessible_ai --hosted --demo --data-dir <tmp> --public-url http://127.0.0.1:<port> --port <port>` with `ACCESSIBLE_AI_TOKEN` set (demo mode: no OpenRouter key needed, see `check_hosted`). Note `Secure` cookies are accepted by Chromium on `http://127.0.0.1`/`localhost` (treated as a secure context), so use `127.0.0.1`. Flow: admin page with the master token creates "Amina" and "Ben" and shows invite links; two Playwright browser contexts open the links, tap the button, land on the app; Amina's context uploads a photo and gets an answer; Ben's gallery stays empty; Ben's context cannot open Amina's `/share/…` without the token but can with it; Amina pairs a camera context via Settings → Pair a camera phone, a camera photo appears only in Amina's app; admin revokes Ben, Ben's page shows "Access was removed."; Amina is unaffected.
- [ ] **Step 2:** Run it: `$PY tests/e2e_multiuser.py`; fix what it finds (the failing layer, not the test).
- [ ] **Step 3:** Run everything: `$PY -m unittest discover -s tests -t .` (all pass, report the count), `cd web-ui && npm run typecheck && npm test`, `cd deploy && node --test`, `$PY tests/e2e_multiuser.py`.
- [ ] **Step 4:** Review for security regressions with a fresh pair of eyes: grep that no code path takes a `user_id` from a client message (`grep -n "message.get(\"user" accessible_ai/`), that no log line includes `Cookie`, `secret`, `invite` or `code=` values, and that `Set-Cookie` is never logged.
- [ ] **Step 5:** Commit: `git add tests && git commit -m "Add two-person end-to-end test"` (with trailer); `git push`.

---

### Task 9: Rollout (needs the owner's approval at each gate)

Run from the owner's session, not by a sub-agent.

- [ ] **9.1 Dry run on Contabo (approval needed to touch the server).** Copy the branch to a scratch directory on the server, start it on port 18780 against a copy of the data directory with `--hosted --public-url https://manu.wiphk.com`, run `scripts/check_public_ws.py`-style local checks and the migration; stop it. The live service is untouched.
- [ ] **9.2 Back up.** Copy `/var/lib/accessible-ai` to `/var/lib/accessible-ai-backup-<date>` (permissions 0700) before the first migrating start.
- [ ] **9.3 Deploy the server (approval).** Update `/opt/accessible-ai`, `systemctl restart accessible-ai`; the first start migrates the owner's data. Confirm `journalctl -u accessible-ai` shows a clean start, the health timer reports `healthy`, and the owner's gallery still lists the existing photos via the old `?token=` link.
- [ ] **9.4 Deploy the Worker (approval).** `cd deploy && npx wrangler deploy`; note the new version id for `wrangler rollback`. Until this runs, `/join` and `/admin` do not exist publicly, and the cookie is not passed to the app.
- [ ] **9.5 Public check.** Run the 4 MB check; open `/admin` with the master token; create a test person; join from a second phone; confirm the two phones do not see each other's photos; revoke the test person; confirm that phone shows "Access was removed."; delete the test person and confirm `users/<id>` is gone.
- [ ] **9.6 Owner sets up their own camera phone** by pairing (not the old token link) and snaps a photo.
- [ ] **9.7 Report:** what runs where, the invite steps, the revoke steps, the rollback (previous Worker version; stop service, move `users/owner/*` back to the data dir root, deploy previous code), and the notes that usage is uncapped and `/var/lib/accessible-ai` has no off-server backup.

## Self-review

- **Spec coverage:** people/devices/tokens (Task 1, 4); storage and migration (1, 7); `Workspace` and rules 1–5 (3, 4, Task 2 for wearable); concurrency limits including live checks (3 for AI slots; the global live-check limit of 2 is implemented in Task 3 with `MAX_LIVE_CHECKS` in `start_live_check`: skip the check when `self.app.live_running >= MAX_LIVE_CHECKS`, using the same drop-the-frame behaviour); admin page (4, 5); join and pairing (4, 5, 6); usage visibility (1, 4); logging and privacy (4, 8 step 4); failure handling (1, 4, 5, 7 refusing to start on a corrupt DB comes from `AccountStore` raising and `build_app` not catching it); wearable removal (2); testing (1, 3, 4, 7, 8); rollout (9).
- **Placeholders:** the `...` bodies in Task 4's isolation test list are specified by the sentence next to them and by the helper pattern shown above them; implementers must write complete bodies (no `...`, no `pass`) before committing.
- **Name consistency:** `Workspace.viewers/phones` replace `preview_clients/phone_clients`; `Application.workspace`, `owner`, `reserve_ai_slot`, `release_ai_slot`, `ai_running`, `begin_request`, `BUSY`, `MAX_AI_REQUESTS`, `MAX_LIVE_CHECKS`, `identify`, `http_response`, `find_share`, `close_device`, `record_answer`, `COOKIE` are used identically across Tasks 3, 4 and 7.
