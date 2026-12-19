# Contabo Hosting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the Accessible AI app on the Contabo server in an OpenRouter-only hosted mode, so phones no longer depend on the PC, the VPN and a reverse-SSH tunnel.

**Architecture:** The same Python app runs on Contabo as a systemd service on `127.0.0.1:18765`, the port Nginx already proxies to. A `--hosted` flag offers only OpenRouter and skips the Codex/Claude CLIs; `--data-dir` keeps all data in one folder. Phones resize photos to the size the server keeps, connections are logged with timestamps, and a timer restarts the service when it stops answering. Spec: `docs/superpowers/specs/2026-12-10-contabo-hosting-design.md`.

**Tech Stack:** Python 3.12 (server) / 3.14 (PC), `websockets` 16, Pillow, `unittest`; Next.js 15 + TypeScript in `web-ui/`; Node 22 (`node --test`, whatsapp-web.js 1.34.8); systemd and Nginx on Ubuntu 24.04.

## Global Constraints

- Never log, print, commit or put in fixtures: image bytes, answer text, prompts, `ACCESSIBLE_AI_TOKEN`, `OPENROUTER_API_KEY`, WhatsApp numbers.
- Without `--hosted` and `--data-dir`, the PC behaviour must not change (same defaults under `.runtime/`, same providers).
- The hosted app listens on loopback only; port 18765; public URL `https://manu.wiphk.com`.
- Server limits stay: 10 MB per image, 25 megapixels, `normalize_image` keeps at most 2048 px on the long side.
- Photos are resized on the phone to at most 2048 px on the long side, JPEG quality 0.9. Smaller photos are sent unchanged.
- Data directory on the server: `/var/lib/accessible-ai` (0700, user `accessible-ai`). Code: `/opt/accessible-ai`. Secrets: `/etc/accessible-ai/env` (root, 0600).
- Health check: every minute, 10 s timeout, at most 3 restarts in 15 minutes.
- Do not run `scripts/host_cloudflare.py`, deploy the Worker, change DNS, or touch the Contabo server while implementing Tasks 1–7. Task 8 is done by the coordinator, with Nurassyl's go-ahead at each gate.
- Generated files under `accessible_ai/web/_next/`, `index.html`, `index.txt`, `404.html` come only from `npm run build` in `web-ui/`; never edit them by hand.

## Execution notes for parallel workers

- Tasks run in waves. Wave 1: Tasks 1, 2, 3, 5, 6 (no shared files). Wave 2: Task 4. Wave 3: Task 7. Task 8 is the coordinator's rollout.
- All workers share one worktree: `C:\Users\nuras\CS_Projects\accessible-ai\.claude\worktrees\contabo-hosting`. Edit **only** the files listed in your task. **Do not run `git add`, `git commit`, `git stash` or `git checkout`**; the coordinator reviews and commits each task.
- Python: use `.venv\Scripts\python.exe` from the main checkout: `C:\Users\nuras\CS_Projects\accessible-ai\.venv\Scripts\python.exe`. Run tests from the worktree root, for example `& C:\Users\nuras\CS_Projects\accessible-ai\.venv\Scripts\python.exe -m unittest tests.test_providers -v`.
- Do not start the real app, do not make model requests, and do not run native typing tests.

## File map

| File | Task | Responsibility |
|---|---|---|
| `accessible_ai/providers.py` | 1 | Selector takes its offered choices and default |
| `accessible_ai/logs.py` (new) | 2 | Timestamped log format; one-line handshake failures |
| `accessible_ai/server.py` | 2 | Connection open/close logs |
| `accessible_ai/whatsapp.py`, `scripts/whatsapp_send.cjs` | 3 | Configurable WhatsApp login folder |
| `deploy/contabo/whatsapp/` (new) | 3 | Server's own whatsapp-web.js package and QR link script |
| `accessible_ai/__main__.py` | 4 | `--hosted`, `--data-dir`, `build_parser`, `build_app`, logging setup |
| `web-ui/lib/resize.ts` (new), `web-ui/lib/backend.ts`, `accessible_ai/web/vendor/photo-resize.js` (new), `phone-camera.html`, `classic.html` | 5 | Resize photos before sending |
| `scripts/health_check.py` (new) | 6 | Probe and restart with a budget |
| `deploy/contabo/*.service`, `*.timer`, `env.example`, `install.sh`, `scripts/check_public_ws.py`, docs | 7 | Server install files, public check, docs |

---

### Task 1: Provider selector with configurable choices

**Files:**
- Modify: `accessible_ai/providers.py`
- Test: `tests/test_providers.py` (append a new class)

**Interfaces:**
- Produces: `HOSTED_CHOICES = ("openrouter",)` in `accessible_ai/providers.py`; `ProviderSelector(answers, claude_chat, apis, availability=None, choices=CHOICES, default="auto")`. `ProviderSelector.choices` is a tuple. `status()["providers"]` lists only `choices`. `select()` raises `ValueError("Unknown AI provider.")` for anything not in `choices`. The constructor raises `ValueError` when `default not in choices`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_providers.py`:

```python
from accessible_ai.providers import HOSTED_CHOICES


class HostedSelectorTests(unittest.IsolatedAsyncioTestCase):
    def make(self):
        api = Mock()
        api.name, api.model, api.available = "OpenRouter", "test/model", True
        api.key_variable = "OPENROUTER_API_KEY"
        api.ask = AsyncMock(return_value="api answer")
        answers = Mock()
        answers.generate = AsyncMock(
            side_effect=lambda image, prompt, knowledge=None, ask=None: ask(image, prompt))
        selector = ProviderSelector(answers, None, {"openrouter": api},
                                    choices=HOSTED_CHOICES, default="openrouter")
        return selector, api

    def test_only_openrouter_is_offered_and_selected(self):
        selector, _ = self.make()
        status = selector.status()
        self.assertEqual(status["selected"], "openrouter")
        self.assertEqual([item["id"] for item in status["providers"]], ["openrouter"])
        self.assertTrue(status["providers"][0]["available"])

    def test_other_providers_are_refused(self):
        selector, _ = self.make()
        for choice in ("auto", "codex", "claude"):
            with self.subTest(choice=choice):
                with self.assertRaisesRegex(ValueError, "Unknown AI provider"):
                    selector.select(choice)

    async def test_requests_go_to_openrouter(self):
        selector, api = self.make()
        self.assertEqual(await selector.generate(b"image", "prompt"), "api answer")
        api.ask.assert_awaited_once_with(b"image", "prompt")

    def test_chats_use_openrouter(self):
        selector, api = self.make()
        self.assertIs(selector.chat_provider(), api)

    def test_default_must_be_offered(self):
        with self.assertRaises(ValueError):
            ProviderSelector(Mock(), None, {}, choices=("openrouter",), default="auto")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m unittest tests.test_providers.HostedSelectorTests -v`
Expected: ImportError on `HOSTED_CHOICES`.

- [ ] **Step 3: Implement**

In `accessible_ai/providers.py`, add after `CHOICES`:

```python
HOSTED_CHOICES = ("openrouter",)  # The server has no Codex or Claude Code CLI.
```

Change `__init__`:

```python
    def __init__(self, answers, claude_chat, apis, availability=None, choices=CHOICES,
                 default="auto"):
        if default not in choices:
            raise ValueError("The default provider must be one of the offered choices.")
        self.answers, self.claude_chat, self.apis = answers, claude_chat, dict(apis)
        self.availability = availability or (lambda: {})
        self.choices = tuple(choices)
        self.selected = default
```

In `status()`, iterate `self.choices` instead of `CHOICES`. In `select()`, test `choice not in self.choices`. Replace the body of `generate` so it no longer builds entries that need Codex:

```python
    async def generate(self, image, prompt, knowledge=None):
        answers, choice = self.answers, self.selected
        if choice in self.apis:
            ask = self.apis[choice].ask
        elif choice == "codex":
            ask = lambda picture, text: answers.codex.ask(picture, text, answers.model)
        elif choice == "claude":
            ask = answers.claude.ask
        else:
            ask = None  # auto: Codex, then Claude Code
        return await answers.generate(image, prompt, knowledge, ask=ask)
```

Update the class docstring to mention `choices` and `default`.

- [ ] **Step 4: Run the provider tests and the server tests**

Run: `python -m unittest tests.test_providers tests.test_server -v`
Expected: all pass (existing tests use the defaults and must not change).

- [ ] **Step 5: Hand back to the coordinator** (no git commands). Suggested message: `Let the provider selector take its offered choices and default`.

---

### Task 2: Timestamped logs and connection logging

**Files:**
- Create: `accessible_ai/logs.py`
- Modify: `accessible_ai/server.py` (imports, `Application.__init__`, `connection`, `send_status`)
- Test: `tests/test_logs.py` (new), `tests/test_server.py` (append to `ServerTests`)

**Interfaces:**
- Produces: `accessible_ai.logs.configure_logging()` (Task 4 calls it from `main()`), `accessible_ai.logs.FORMAT`, `accessible_ai.logs.OneLineHandshakeErrors`. Log lines from logger `accessible_ai.server` at INFO:
  - `connection <id> opened role=<viewer|camera>`
  - `connection <id> registered as phone`
  - `connection <id> closed role=<viewer|camera|phone> after <seconds>s code=<close code>`
  - `connection <id> closed by server: a send took over 2s`
- Do **not** edit `accessible_ai/__main__.py` (Task 4 owns it).

- [ ] **Step 1: Write the failing log-format tests**

Create `tests/test_logs.py`:

```python
import logging
import sys
import unittest

from accessible_ai.logs import FORMAT, OneLineHandshakeErrors


def record_with(message, exc_info=None):
    return logging.LogRecord("websockets.server", logging.ERROR, __file__, 1, message, (), exc_info)


class LogTests(unittest.TestCase):
    def test_handshake_failure_becomes_one_line_with_its_cause(self):
        try:
            try:
                raise EOFError("stream ends after 0 bytes")
            except EOFError as cause:
                raise ValueError("did not receive a valid HTTP request") from cause
        except ValueError:
            record = record_with("opening handshake failed", sys.exc_info())
        self.assertTrue(OneLineHandshakeErrors().filter(record))
        self.assertIsNone(record.exc_info)
        self.assertEqual(record.getMessage(),
                         "opening handshake failed: EOFError: stream ends after 0 bytes")

    def test_other_records_keep_their_traceback(self):
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            record = record_with("something else", sys.exc_info())
        self.assertTrue(OneLineHandshakeErrors().filter(record))
        self.assertIsNotNone(record.exc_info)

    def test_format_has_a_timestamp(self):
        self.assertTrue(FORMAT.startswith("%(asctime)s"))
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest tests.test_logs -v`
Expected: `ModuleNotFoundError: No module named 'accessible_ai.logs'`.

- [ ] **Step 3: Create `accessible_ai/logs.py`**

```python
"""Timestamped logging, with one line per failed WebSocket handshake instead of a traceback."""

import logging

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class OneLineHandshakeErrors(logging.Filter):
    """websockets logs every dropped handshake with a full traceback. Keep only the cause."""

    def filter(self, record):
        if record.exc_info and record.getMessage() == "opening handshake failed":
            error = record.exc_info[1]
            cause = error.__cause__ or error
            record.msg = "opening handshake failed: %s: %s"
            record.args = (type(cause).__name__, cause)
            record.exc_info = None
            record.exc_text = None
        return True


def configure_logging():
    """WARNING for libraries, INFO for this app's connection log, timestamps on every line."""
    logging.basicConfig(level=logging.WARNING, format=FORMAT, force=True)
    logging.getLogger("accessible_ai").setLevel(logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.addFilter(OneLineHandshakeErrors())
```

- [ ] **Step 4: Run `tests.test_logs` and see it pass**

- [ ] **Step 5: Write the failing connection-log tests**

Append to class `ServerTests` in `tests/test_server.py` (the file already imports `asyncio`, `json`, `connect`; the server in `asyncSetUp` has no token):

```python
    async def wait_for_log(self, logs, text):
        for _ in range(100):
            if any(text in line for line in logs.output):
                return
            await asyncio.sleep(0.02)
        self.fail(f"no log line containing {text!r}: {logs.output}")

    async def test_viewer_connection_is_logged_on_open_and_close(self):
        with self.assertLogs("accessible_ai.server", "INFO") as logs:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
            await self.wait_for_log(logs, " closed ")
        opened = [line for line in logs.output if " opened " in line]
        closed = [line for line in logs.output if " closed " in line]
        self.assertEqual(len(opened), 1)
        self.assertIn("role=viewer", opened[0])
        self.assertRegex(closed[0], r"connection [0-9a-f]{6} closed role=viewer after \d+\.\ds code=1000")

    async def test_phone_registration_is_logged_without_payloads(self):
        secret_prompt = "PRIVATE-PROMPT-TEXT-123"
        with self.assertLogs("accessible_ai.server", "INFO") as logs:
            async with connect(self.url) as websocket:
                await websocket.recv()
                await websocket.send(json.dumps({"type": "camera_register", "source": "phone"}))
                await self.wait_for_log(logs, "registered as phone")
                await websocket.send(json.dumps({"type": "image", "data": "not-base64!",
                                                 "prompt": secret_prompt}))
                while json.loads(await websocket.recv()).get("type") != "error":
                    pass  # registration first sends stream_control; wait for the rejection
            await self.wait_for_log(logs, " closed ")
        self.assertTrue(any("closed role=phone" in line for line in logs.output))
        self.assertFalse(any(secret_prompt in line or "not-base64" in line for line in logs.output))
```

- [ ] **Step 6: Run to verify they fail**

Run: `python -m unittest tests.test_server.ServerTests.test_viewer_connection_is_logged_on_open_and_close tests.test_server.ServerTests.test_phone_registration_is_logged_without_payloads -v`
Expected: FAIL, "no logs of level INFO or higher triggered on accessible_ai.server".

- [ ] **Step 7: Implement the connection log in `accessible_ai/server.py`**

Add `import secrets` and `import time` to the imports. In `Application.__init__`, add:

```python
        self.connection_ids = {}  # websocket -> short id used only in the connection log
```

In `connection()`, before `try:` add:

```python
        connection_id = secrets.token_hex(3)
        opened = time.monotonic()
        is_viewer = False
        self.connection_ids[websocket] = connection_id
```

Right after `is_viewer = (parse_qs(...) ...) == ["1"]` add:

```python
            LOGGER.info("connection %s opened role=%s", connection_id,
                        "viewer" if is_viewer else "camera")
```

In the `camera_register` branch, after `self.phone_clients.add(websocket)`:

```python
                        LOGGER.info("connection %s registered as phone", connection_id)
```

In the `finally:` block, directly after the existing line `was_phone = websocket in self.phone_clients`:

```python
            LOGGER.info("connection %s closed role=%s after %.1fs code=%s", connection_id,
                        "viewer" if is_viewer else ("phone" if was_phone else "camera"),
                        time.monotonic() - opened, websocket.close_code)
            self.connection_ids.pop(websocket, None)
```

Replace `send_status` with:

```python
    async def send_status(self, client, snapshot):
        try:
            await asyncio.wait_for(client.send(snapshot), 2)
        except (ConnectionClosed, TimeoutError) as error:
            if isinstance(error, TimeoutError):
                LOGGER.info("connection %s closed by server: a send took over 2s",
                            self.connection_ids.get(client, "unknown"))
            self.clients.discard(client)
            await client.close()
```

- [ ] **Step 8: Run the whole server and log suites**

Run: `python -m unittest tests.test_logs tests.test_server -v`
Expected: all pass.

- [ ] **Step 9: Hand back to the coordinator.** Suggested message: `Log WebSocket connections with timestamps and shorten handshake errors`.

---

### Task 3: Configurable WhatsApp login folder and the server's WhatsApp package

**Files:**
- Modify: `accessible_ai/whatsapp.py`, `scripts/whatsapp_send.cjs`
- Create: `deploy/contabo/whatsapp/package.json`, `deploy/contabo/whatsapp/package-lock.json` (generated), `deploy/contabo/whatsapp/link.cjs`
- Test: `tests/test_whatsapp.py` (append)

**Interfaces:**
- Produces: `accessible_ai.whatsapp.AUTH_VARIABLE = "ACCESSIBLE_AI_WHATSAPP_AUTH"`; `WhatsAppDelivery(path=None, send=None, skill_script=None, auth_dir=None)`. When `auth_dir` is set, the sender subprocess gets `ACCESSIBLE_AI_WHATSAPP_AUTH=<auth_dir>` in its environment; when `None`, the environment is inherited unchanged (`env=None`).
- `scripts/whatsapp_send.cjs` uses `process.env.ACCESSIBLE_AI_WHATSAPP_AUTH` as the LocalAuth `dataPath`, falling back to today's `~/.config/hall17-whatsapp`.
- `deploy/contabo/whatsapp/link.cjs` is also the `ACCESSIBLE_AI_WHATSAPP_SKILL` anchor on the server: `whatsapp_send.cjs` resolves `whatsapp-web.js` relative to it.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_whatsapp.py`:

```python
import tempfile
from pathlib import Path
from unittest.mock import patch

from accessible_ai.whatsapp import AUTH_VARIABLE, WhatsAppDelivery


class FakeProcess:
    returncode = 0

    async def communicate(self, payload):
        return b'{"sent":true}', b""


class WhatsAppAuthFolderTests(unittest.IsolatedAsyncioTestCase):
    async def send_with(self, auth_dir):
        with tempfile.TemporaryDirectory() as folder:
            skill = Path(folder) / "link.cjs"
            skill.write_text("// anchor", encoding="utf-8")
            delivery = WhatsAppDelivery(Path(folder) / "recipients.json", skill_script=skill,
                                        auth_dir=auth_dir)
            with patch("asyncio.create_subprocess_exec", return_value=FakeProcess()) as started:
                await delivery._send("+15551234567", "answer", b"\xff\xd8photo")
            return started.call_args.kwargs["env"]

    async def test_auth_folder_is_passed_to_the_sender(self):
        env = await self.send_with(Path("/var/lib/accessible-ai/whatsapp-auth"))
        self.assertEqual(Path(env[AUTH_VARIABLE]), Path("/var/lib/accessible-ai/whatsapp-auth"))
        self.assertIn("PATH", env)  # the rest of the environment is kept

    async def test_without_auth_folder_the_environment_is_inherited(self):
        self.assertIsNone(await self.send_with(None))
```

(If `unittest` is not yet imported in that file, it is: check the top; add `import unittest` only if missing.)

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest tests.test_whatsapp.WhatsAppAuthFolderTests -v`
Expected: ImportError on `AUTH_VARIABLE`.

- [ ] **Step 3: Implement in `accessible_ai/whatsapp.py`**

Add below `DEFAULT_SKILL_SCRIPT`:

```python
AUTH_VARIABLE = "ACCESSIBLE_AI_WHATSAPP_AUTH"  # LocalAuth folder for the linked session
```

Change the constructor signature and store the folder:

```python
    def __init__(self, path=None, send=None, skill_script=None, auth_dir=None):
        ...existing lines...
        self.auth_dir = Path(auth_dir) if auth_dir else None
```

In `_send`, build the environment and pass it:

```python
        env = None if self.auth_dir is None else {**os.environ, AUTH_VARIABLE: str(self.auth_dir)}
        process = await asyncio.create_subprocess_exec(
            "node", str(helper), str(self.skill_script),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env=env,
        )
```

- [ ] **Step 4: Update `scripts/whatsapp_send.cjs`**

Replace `const dataPath = path.join(os.homedir(), '.config', 'hall17-whatsapp');` with:

```js
  // The hosted app keeps its own session under its data folder; the PC keeps the skill's.
  const dataPath = process.env.ACCESSIBLE_AI_WHATSAPP_AUTH ||
    path.join(os.homedir(), '.config', 'hall17-whatsapp');
```

- [ ] **Step 5: Create `deploy/contabo/whatsapp/package.json`**

```json
{
  "name": "accessible-ai-whatsapp",
  "private": true,
  "description": "WhatsApp Web client for the hosted Accessible AI app (used by scripts/whatsapp_send.cjs and link.cjs).",
  "dependencies": {
    "qrcode-terminal": "0.12.0",
    "whatsapp-web.js": "1.34.8"
  }
}
```

Generate the lock file without installing anything: `npm install --package-lock-only` inside `deploy/contabo/whatsapp/`. Check that `node_modules/` was **not** created there (delete it if it was; it must not be committed).

- [ ] **Step 6: Create `deploy/contabo/whatsapp/link.cjs`**

```js
// Link the hosted app's WhatsApp account once. Prints a QR code to scan in WhatsApp >
// Settings > Linked devices > Link a device, then exits when the session is saved.
// This file is also the anchor scripts/whatsapp_send.cjs resolves whatsapp-web.js from
// (ACCESSIBLE_AI_WHATSAPP_SKILL), so it must stay in this folder.
const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcode = require('qrcode-terminal');

const dataPath = process.env.ACCESSIBLE_AI_WHATSAPP_AUTH;
if (!dataPath) {
  console.error('Set ACCESSIBLE_AI_WHATSAPP_AUTH to the WhatsApp data folder.');
  process.exit(2);
}
const client = new Client({
  authStrategy: new LocalAuth({ dataPath }),
  puppeteer: { headless: true, args: ['--no-sandbox'] },
});
client.on('qr', qr => {
  console.log('Scan this in WhatsApp > Settings > Linked devices > Link a device:');
  qrcode.generate(qr, { small: true });
});
client.once('ready', async () => {
  console.log('Linked. Saving the session...');
  await new Promise(resolve => setTimeout(resolve, 5000));
  await client.destroy();
  console.log('Done.');
  process.exit(0);
});
client.once('auth_failure', message => {
  console.error('WhatsApp authentication failed:', message);
  process.exit(1);
});
client.initialize();
```

- [ ] **Step 7: Run all WhatsApp checks**

Run:
```
python -m unittest tests.test_whatsapp -v
node --check scripts/whatsapp_send.cjs
node --check deploy/contabo/whatsapp/link.cjs
node --test scripts/whatsapp_send.test.cjs
```
Expected: all pass. No real WhatsApp message is sent by any of these.

- [ ] **Step 8: Hand back to the coordinator.** Suggested message: `Let the WhatsApp sender use a configurable login folder; add the server's WhatsApp package`.

---

### Task 4: Hosted mode and one data directory

Depends on Tasks 1, 2 and 3.

**Files:**
- Modify: `accessible_ai/__main__.py`
- Test: `tests/test_cli.py` (append)

**Interfaces:**
- Consumes: `HOSTED_CHOICES` and `ProviderSelector(..., choices=, default=)` (Task 1); `configure_logging()` (Task 2); `WhatsAppDelivery(path, auth_dir=)` (Task 3); `OPENROUTER_KEY_VARIABLE` from `accessible_ai.openai_api`.
- Produces (Task 7 relies on these):
  - `build_parser() -> argparse.ArgumentParser` with new flags `--hosted` (store_true) and `--data-dir` (Path).
  - `check_hosted(options) -> None`: when `options.hosted`, sets `options.no_desktop = True`; raises `ValueError` if `options.host` is not one of `127.0.0.1`, `::1`, `localhost`, or if `OPENROUTER_API_KEY` is empty and `options.demo` is false. Does nothing when not hosted.
  - `DataPaths(photos, knowledge, recipients, whatsapp_auth)` frozen dataclass and `data_paths(options) -> DataPaths`.
  - `build_app(options) -> Application`: everything `run()` did before starting desktop hooks and the server.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_cli.py`:

```python
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from accessible_ai.__main__ import build_app, build_parser, check_hosted, data_paths

KEY = {"OPENROUTER_API_KEY": "sk-or-test"}


def parse(*args):
    options = build_parser().parse_args(list(args))
    options.token = ""
    return options


class DataPathTests(unittest.TestCase):
    def test_data_dir_holds_everything(self):
        paths = data_paths(parse("--data-dir", "/srv/data"))
        self.assertEqual(paths.photos, Path("/srv/data/photos"))
        self.assertEqual(paths.knowledge, Path("/srv/data/knowledge.json"))
        self.assertEqual(paths.recipients, Path("/srv/data/whatsapp-recipients.json"))
        self.assertEqual(paths.whatsapp_auth, Path("/srv/data/whatsapp-auth"))

    def test_item_flags_override_the_data_dir(self):
        paths = data_paths(parse("--data-dir", "/srv/data", "--photo-dir", "/p",
                                 "--knowledge-file", "/k.json"))
        self.assertEqual((paths.photos, paths.knowledge), (Path("/p"), Path("/k.json")))

    def test_default_stays_in_runtime_and_keeps_the_pc_whatsapp_session(self):
        paths = data_paths(parse())
        self.assertEqual(paths.photos.parent.name, ".runtime")
        self.assertIsNone(paths.whatsapp_auth)


class HostedOptionTests(unittest.TestCase):
    def test_hosted_turns_off_the_desktop(self):
        options = parse("--hosted", "--host", "127.0.0.1")
        with patch.dict(os.environ, KEY):
            check_hosted(options)
        self.assertTrue(options.no_desktop)

    def test_hosted_refuses_a_public_bind(self):
        with patch.dict(os.environ, KEY), self.assertRaisesRegex(ValueError, "loopback"):
            check_hosted(parse("--hosted", "--host", "0.0.0.0"))

    def test_hosted_needs_the_openrouter_key_unless_demo(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
                check_hosted(parse("--hosted", "--host", "127.0.0.1"))
            check_hosted(parse("--hosted", "--host", "127.0.0.1", "--demo"))

    def test_without_hosted_nothing_changes(self):
        options = parse()
        check_hosted(options)
        self.assertFalse(options.no_desktop)


class HostedAppTests(unittest.TestCase):
    def test_hosted_app_uses_only_openrouter_and_never_looks_for_the_clis(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, KEY), \
                patch("accessible_ai.__main__.find_codex", side_effect=AssertionError("codex")), \
                patch("accessible_ai.__main__.find_claude", side_effect=AssertionError("claude")):
            options = parse("--hosted", "--host", "127.0.0.1", "--data-dir", folder)
            check_hosted(options)
            app = build_app(options)
            status = app.selector.status()
            self.assertEqual([item["id"] for item in status["providers"]], ["openrouter"])
            self.assertEqual(status["selected"], "openrouter")
            self.assertIsNone(app.chat_provider)
            self.assertEqual(app.photos.directory, Path(folder) / "photos")
            self.assertEqual(app.knowledge.path, Path(folder) / "knowledge.json")
            self.assertEqual(app.whatsapp.path, Path(folder) / "whatsapp-recipients.json")
            self.assertEqual(app.whatsapp.auth_dir, Path(folder) / "whatsapp-auth")
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest tests.test_cli -v`
Expected: ImportError on `build_app`.

- [ ] **Step 3: Implement in `accessible_ai/__main__.py`**

Imports to add: `from dataclasses import dataclass`, `from .logs import configure_logging`, `from .openai_api import OPENROUTER_KEY_VARIABLE` (merge with the existing `OpenAIAnswer` import), `from .providers import HOSTED_CHOICES, ProviderSelector`.

Add near the top, after `TOKEN_PATTERN`:

```python
ROOT = Path(__file__).resolve().parents[1]
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


@dataclass(frozen=True)
class DataPaths:
    photos: Path
    knowledge: Path
    recipients: Path
    whatsapp_auth: Path | None  # None keeps the WhatsApp skill's own session folder (the PC)


def data_paths(options):
    base = options.data_dir or ROOT / ".runtime"
    return DataPaths(
        photos=options.photo_dir or base / "photos",
        knowledge=options.knowledge_file or base / "knowledge.json",
        recipients=base / "whatsapp-recipients.json",
        whatsapp_auth=options.data_dir / "whatsapp-auth" if options.data_dir else None,
    )


def check_hosted(options):
    """Hosted mode runs on a server: OpenRouter only, no desktop, loopback only."""
    if not options.hosted:
        return
    if options.host not in LOOPBACK_HOSTS:
        raise ValueError("--hosted listens on a loopback address only (127.0.0.1, ::1 or localhost); "
                         "Nginx is the public entry.")
    if not options.demo and not os.environ.get(OPENROUTER_KEY_VARIABLE, "").strip():
        raise ValueError(f"--hosted needs {OPENROUTER_KEY_VARIABLE} in the environment.")
    options.no_desktop = True
```

Replace the start of `run()` (from `state = ResponseState()` through the `app = Application(...)` call) with a new function `build_app(options)` and call it from `run()`:

```python
def build_app(options):
    paths = data_paths(options)
    provider = CodexAnswer(options.model, options.timeout, demo=options.demo)
    chat_provider = None
    if not options.hosted:
        try:
            if not options.demo:
                find_claude()
            chat_provider = ClaudeChat(paths.photos / "chats", timeout=options.timeout,
                                       demo=options.demo)
        except RuntimeError:
            chat_provider = None  # Without Claude Code, photos are answered one at a time by Codex.
    knowledge = KnowledgeBase(paths.knowledge)

    def missing(finder):
        try:
            finder()
        except RuntimeError as error:
            return str(error)
        return ""

    apis = {
        "openrouter": OpenAIAnswer.openrouter(
            options.openrouter_model or os.environ.get("OPENROUTER_MODEL"),
            options.timeout, demo=options.demo),
    }
    if options.hosted:
        selector = ProviderSelector(provider, None, apis, choices=HOSTED_CHOICES,
                                    default="openrouter")
    else:
        selector = ProviderSelector(
            provider, chat_provider, apis,
            availability=lambda: {} if options.demo else
            {name: reason for name, reason in (("codex", missing(find_codex)),) if reason})
    return Application(ResponseState(), selector, prompt=options.prompt, token=options.token,
                       knowledge=knowledge,
                       manual_camera_submit=options.manual_camera_submit,
                       whatsapp=None if options.demo else
                       WhatsAppDelivery(paths.recipients, auth_dir=paths.whatsapp_auth),
                       share_origin=options.public_url,
                       page_checker=check_page_png if PAGE_CHECK_AVAILABLE else None,
                       live_checker=live_outline if PAGE_CHECK_AVAILABLE else None,
                       photos=PhotoStore(paths.photos),
                       chat_provider=chat_provider, selector=selector)
```

Then `run()` starts with:

```python
async def run(options):
    app = build_app(options)
    state = app.state
    desktop = None
    context = None
    ...existing TLS code...
    if not options.demo and not options.hosted:
        try:
            find_codex()
        except RuntimeError:
            find_claude()  # Codex is optional while Claude Code can answer.
    if not options.no_desktop:
        ...existing desktop code, which uses `state`...
```

Keep the existing print lines, but for hosted mode print `Accessible AI (hosted) is listening on http://<host>:<port>/` instead of the "Open this URL on your phone (same Wi-Fi)" and corner-hotkey lines, and print `DEMO: uses a fixed response without calling a model.` in demo mode.

Move all `parser.add_argument(...)` calls from `main()` into `build_parser()`, and add:

```python
    parser.add_argument("--hosted", action="store_true",
                        help="Run on a server: OpenRouter only, no desktop, loopback only")
    parser.add_argument("--data-dir", type=Path,
                        help="One folder for photos, chats, the knowledge base and WhatsApp data")
```

In `main()`: `parser = build_parser()`, `options = parser.parse_args()`, then after the existing validation add:

```python
    try:
        check_hosted(options)
    except ValueError as error:
        parser.error(str(error))
```

Replace `logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")` with `configure_logging()`, and remove `import logging` if it becomes unused.

Check that `Application` stores the state it is given as `self.state` (it does: `self.state, self.provider = state, provider`).

- [ ] **Step 4: Run the CLI tests, then everything**

Run: `python -m unittest tests.test_cli -v`, then `python -m unittest discover -s tests -v`
Expected: all pass. (`test_hosting`, `test_server`, `test_providers` must still pass unchanged.)

- [ ] **Step 5: Smoke-test the demo locally on a spare port**

Run (PowerShell), then stop it with Ctrl+C after it prints that it is listening:
```
$env:OPENROUTER_API_KEY=''; & C:\Users\nuras\CS_Projects\accessible-ai\.venv\Scripts\python.exe -m accessible_ai --hosted --demo --host 127.0.0.1 --port 18998 --data-dir $env:TEMP\aa-hosted-demo
```
Expected: starts without looking for Codex or Claude; log lines have timestamps. Remove `$env:TEMP\aa-hosted-demo` afterwards.

- [ ] **Step 6: Hand back to the coordinator.** Suggested message: `Add --hosted (OpenRouter only) and --data-dir`.

---

### Task 5: Resize photos on the phone before sending

**Files:**
- Create: `web-ui/lib/resize.ts`, `web-ui/tests/resize.test.mjs`, `accessible_ai/web/vendor/photo-resize.js`
- Modify: `web-ui/lib/backend.ts` (`uploadToGallery`), `web-ui/package.json` (`test` script), `accessible_ai/web/phone-camera.html`, `accessible_ai/web/classic.html`
- Regenerate (via `npm run build` only): `accessible_ai/web/_next/**`, `accessible_ai/web/index.html`, `index.txt`, `404.html`

**Interfaces:**
- Produces: `MAX_PHOTO_SIDE = 2048`, `fitWithin(width, height, max?) -> {width, height}`, `resizeForUpload(photo: Blob, max?, quality?) -> Promise<Blob>` in `web-ui/lib/resize.ts`; global `window.resizePhotoForUpload(photo, max?, quality?) -> Promise<Blob>` from `/vendor/photo-resize.js`.
- `uploadToGallery` is used by both the gallery upload and the browser-camera snap in `CameraPreviewView.tsx`, so resizing inside it covers both; `CameraPreviewView.tsx` needs no change.

- [ ] **Step 1: Write the failing test**

Create `web-ui/tests/resize.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitWithin, MAX_PHOTO_SIDE } from '../lib/resize.ts';

test('caps the long side at 2048 and keeps the aspect ratio', () => {
  assert.equal(MAX_PHOTO_SIDE, 2048);
  assert.deepEqual(fitWithin(4000, 3000), { width: 2048, height: 1536 });
  assert.deepEqual(fitWithin(1944, 2592), { width: 1536, height: 2048 });
});

test('never enlarges a smaller photo', () => {
  assert.deepEqual(fitWithin(640, 480), { width: 640, height: 480 });
  assert.deepEqual(fitWithin(2048, 1000), { width: 2048, height: 1000 });
});

test('keeps a very thin image at least one pixel high', () => {
  assert.deepEqual(fitWithin(10000, 2), { width: 2048, height: 1 });
});
```

Add to `web-ui/package.json` `scripts`: `"test": "node --test tests/"`.

- [ ] **Step 2: Run to verify failure**

Run (in `web-ui/`): `npm test`
Expected: FAIL, cannot find module `../lib/resize.ts`.

- [ ] **Step 3: Create `web-ui/lib/resize.ts`**

```ts
/** The PC keeps at most this many pixels on a photo's long side (normalize_image in server.py). */
export const MAX_PHOTO_SIDE = 2048;

/** The size that fits within `max` on both sides, keeping the aspect ratio. Never enlarges. */
export function fitWithin(
  width: number,
  height: number,
  max: number = MAX_PHOTO_SIDE
): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

/**
 * Shrinks a photo to the size the PC keeps, as JPEG, before it is sent, so a weak phone
 * connection carries less data. Photos already small enough, and images the browser cannot
 * decode, are returned unchanged; the PC still checks and normalizes every image.
 */
export async function resizeForUpload(
  photo: Blob,
  max: number = MAX_PHOTO_SIDE,
  quality = 0.9
): Promise<Blob> {
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(photo, { imageOrientation: 'from-image' });
  } catch {
    return photo;
  }
  try {
    if (Math.max(bitmap.width, bitmap.height) <= max) return photo;
    const size = fitWithin(bitmap.width, bitmap.height, max);
    const canvas = document.createElement('canvas');
    canvas.width = size.width;
    canvas.height = size.height;
    const context = canvas.getContext('2d');
    if (!context) return photo;
    context.drawImage(bitmap, 0, 0, size.width, size.height);
    const resized = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', quality)
    );
    return resized ?? photo;
  } finally {
    bitmap.close();
  }
}
```

- [ ] **Step 4: Run `npm test` in `web-ui/` and see it pass.** If Node reports a syntax error for `export` in a `.ts` file, run `node --experimental-detect-module --test tests/` and put that in the `test` script instead.

- [ ] **Step 5: Use it in `uploadToGallery`** (`web-ui/lib/backend.ts`)

Add `import { resizeForUpload } from './resize';` with the other imports, and change the line inside the `for (const blob of blobs)` loop:

```ts
        const data = await blobToBase64(await resizeForUpload(blob));
```

Update the doc comment above `uploadToGallery` to say photos are shrunk to the size the PC keeps before sending.

- [ ] **Step 6: Create `accessible_ai/web/vendor/photo-resize.js`** for the two plain HTML pages

```js
// Shrinks a photo to the size the PC keeps (2048 px on the long side) before it is sent.
// Same rule as web-ui/lib/resize.ts: keep the two in step. Small photos and images the
// browser cannot decode are returned unchanged; the PC still checks every image.
window.resizePhotoForUpload = async function (photo, max = 2048, quality = 0.9) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(photo, { imageOrientation: 'from-image' });
  } catch {
    return photo;
  }
  try {
    const longSide = Math.max(bitmap.width, bitmap.height);
    if (longSide <= max) return photo;
    const scale = max / longSide;
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise(resolve =>
      canvas.toBlob(blob => resolve(blob || photo), 'image/jpeg', quality));
  } finally {
    bitmap.close();
  }
};
```

- [ ] **Step 7: Use it in `accessible_ai/web/phone-camera.html`**

Add `<script src="/vendor/photo-resize.js"></script>` immediately before the page's main inline `<script>`. In `capture()`, after the `if (!blob || blob.type !== 'image/jpeg') { ... }` block and before the 10 MB check, add:

```js
        blob = await window.resizePhotoForUpload(blob);
```

- [ ] **Step 8: Use it in `accessible_ai/web/classic.html`**

Add the same `<script src="/vendor/photo-resize.js"></script>` before the main inline script. In `element('send').onclick`, read the resized photo instead of `imageFile`:

```js
      const photo = await window.resizePhotoForUpload(imageFile);
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(new Error('Unable to read this image.'));
        reader.readAsDataURL(photo);
      });
```

- [ ] **Step 9: Type-check, build and run the browser tests**

Run in `web-ui/`: `npx tsc --noEmit`, then `npm run build` (this regenerates `accessible_ai/web/` output; do not edit those files by hand).
Run from the worktree root: `python tests/e2e_browser.py` (demo mode, no model calls).
Expected: all pass. The browser test uploads a 96 × 64 PNG, which is under 2048 px and so is sent unchanged.

- [ ] **Step 10: Check the server serves the new script**

Run: `python -m unittest tests.test_server -v` (it serves `/vendor/` files; `.js` is an allowed type).
Expected: pass.

- [ ] **Step 11: Hand back to the coordinator.** Suggested message: `Resize photos to 2048 px on the phone before sending`.

---

### Task 6: Health check that restarts the service

**Files:**
- Create: `scripts/health_check.py`, `tests/test_health_check.py`

**Interfaces:**
- Produces: `scripts/health_check.py` with `async probe(url, token, timeout=10.0) -> str | None` (None means healthy; otherwise a short reason that never contains the token), `may_restart(history, now) -> (bool, list[float])`, `main(argv=None) -> int`. Command-line flags: `--url` (default `ws://127.0.0.1:18765/ws?preview=1`), `--state` (default `/var/lib/accessible-ai-health/restarts.json`), `--unit` (default `accessible-ai`), `--timeout` (default 10). Reads the token from `ACCESSIBLE_AI_TOKEN`. Exit codes: 0 healthy, 1 restarted, 2 unhealthy but restart budget used up.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_health_check.py`:

```python
import asyncio
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import health_check  # noqa: E402

TOKEN = "health-check-token-1234"


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def serve_with(self, handler):
        server = await serve(handler, "127.0.0.1", 0)
        self.addAsyncCleanup(self.close, server)
        return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws?preview=1"

    async def close(self, server):
        server.close()
        await server.wait_closed()

    async def test_status_message_means_healthy(self):
        seen = {}

        async def healthy(websocket):
            seen["auth"] = websocket.request.headers.get("Authorization")
            await websocket.send(json.dumps({"type": "status", "phase": "idle"}))
            await asyncio.sleep(1)

        url = await self.serve_with(healthy)
        self.assertIsNone(await health_check.probe(url, TOKEN, timeout=5))
        self.assertEqual(seen["auth"], f"Bearer {TOKEN}")

    async def test_silent_server_times_out(self):
        async def silent(websocket):
            await asyncio.sleep(5)

        url = await self.serve_with(silent)
        reason = await health_check.probe(url, TOKEN, timeout=0.5)
        self.assertIn("no status", reason)
        self.assertNotIn(TOKEN, reason)

    async def test_refused_connection_is_reported(self):
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            port = spare.getsockname()[1]
        reason = await health_check.probe(f"ws://127.0.0.1:{port}/ws", TOKEN, timeout=2)
        self.assertIn("cannot connect", reason)


class BudgetTests(unittest.TestCase):
    def test_three_restarts_in_fifteen_minutes_is_the_limit(self):
        now = 10_000.0
        self.assertTrue(health_check.may_restart([now - 60, now - 120], now)[0])
        self.assertFalse(health_check.may_restart([now - 60, now - 120, now - 180], now)[0])
        allowed, recent = health_check.may_restart([now - 16 * 60, now - 60], now)
        self.assertTrue(allowed)
        self.assertEqual(recent, [now - 60])


class MainTests(unittest.TestCase):
    def run_main(self, reason, history):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "restarts.json"
            if history is not None:
                state.write_text(json.dumps(history), encoding="utf-8")

            async def fake_probe(url, token, timeout=10.0):
                return reason

            with patch.object(health_check, "probe", fake_probe), \
                    patch.object(health_check.subprocess, "run") as run, \
                    patch.dict("os.environ", {"ACCESSIBLE_AI_TOKEN": TOKEN}):
                code = health_check.main(["--state", str(state)])
            saved = json.loads(state.read_text(encoding="utf-8")) if state.exists() else None
            return code, run, saved

    def test_healthy_does_nothing(self):
        code, run, saved = self.run_main(None, None)
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertIsNone(saved)

    def test_unhealthy_restarts_and_records_it(self):
        code, run, saved = self.run_main("no status within 10s", [])
        self.assertEqual(code, 1)
        run.assert_called_once_with(["systemctl", "restart", "accessible-ai"], check=True)
        self.assertEqual(len(saved), 1)

    def test_budget_used_up_stops_restarting(self):
        import time
        now = time.time()
        code, run, _ = self.run_main("no status within 10s", [now - 30, now - 60, now - 90])
        self.assertEqual(code, 2)
        run.assert_not_called()
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest tests.test_health_check -v`
Expected: `ModuleNotFoundError: No module named 'health_check'`.

- [ ] **Step 3: Create `scripts/health_check.py`**

```python
"""Restart the hosted app when it stops answering. Run every minute by accessible-ai-health.timer.

Opens one authenticated WebSocket on loopback and waits for the app's first status message.
On failure it restarts the service, at most MAX_RESTARTS times in WINDOW seconds, so a broken
deploy is reported instead of restarted forever. The token is read from the environment and
is never printed.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from websockets.asyncio.client import connect

URL = "ws://127.0.0.1:18765/ws?preview=1"
STATE = "/var/lib/accessible-ai-health/restarts.json"
MAX_RESTARTS = 3
WINDOW = 15 * 60


async def probe(url, token, timeout=10.0):
    """None when the app sends its status in time; otherwise a short reason."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with asyncio.timeout(timeout):
            async with connect(url, additional_headers=headers, open_timeout=None) as websocket:
                message = json.loads(await websocket.recv())
    except TimeoutError:
        return f"no status within {timeout:g}s"
    except OSError as error:
        return f"cannot connect: {type(error).__name__}"
    except Exception as error:  # handshake refused, bad message, closed early
        return f"connection failed: {type(error).__name__}"
    if not isinstance(message, dict) or message.get("type") != "status":
        return "the first message was not a status"
    return None


def may_restart(history, now):
    recent = [moment for moment in history if now - moment < WINDOW]
    return len(recent) < MAX_RESTARTS, recent


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=URL)
    parser.add_argument("--state", type=Path, default=Path(STATE))
    parser.add_argument("--unit", default="accessible-ai")
    parser.add_argument("--timeout", type=float, default=10.0)
    options = parser.parse_args(argv)
    reason = asyncio.run(probe(options.url, os.environ.get("ACCESSIBLE_AI_TOKEN", ""),
                               options.timeout))
    if reason is None:
        print("healthy")
        return 0
    try:
        history = json.loads(options.state.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        history = []
    allowed, recent = may_restart(history, time.time())
    if not allowed:
        print(f"unhealthy ({reason}); already restarted {MAX_RESTARTS} times in 15 minutes, "
              "not restarting again", file=sys.stderr)
        return 2
    print(f"unhealthy ({reason}); restarting {options.unit}", file=sys.stderr)
    subprocess.run(["systemctl", "restart", options.unit], check=True)
    recent.append(time.time())
    options.state.parent.mkdir(parents=True, exist_ok=True)
    options.state.write_text(json.dumps(recent), encoding="utf-8")
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run the tests and see them pass**

Run: `python -m unittest tests.test_health_check -v`
Expected: all pass. Also run `python -m unittest tests.test_server -v` to confirm the real server accepts `Authorization: Bearer` (already covered by `test_bearer_token_is_accepted`).

- [ ] **Step 5: Hand back to the coordinator.** Suggested message: `Add a health check that restarts the hosted app with a restart budget`.

---

### Task 7: Server install files, public check and docs

Depends on Task 4 (`build_parser`, `check_hosted`) and Task 6 (`scripts/health_check.py`).

**Files:**
- Create: `deploy/contabo/accessible-ai.service`, `deploy/contabo/accessible-ai-health.service`, `deploy/contabo/accessible-ai-health.timer`, `deploy/contabo/env.example`, `deploy/contabo/install.sh`, `scripts/check_public_ws.py`, `tests/test_deploy_contabo.py`
- Modify: `deploy/contabo/README.md`, `README.md` (hosting section), `AGENTS.md` (code map and safety notes)

**Interfaces:**
- Consumes: `build_parser()`, `check_hosted()` (Task 4); `scripts/health_check.py` flags (Task 6).
- Produces: `scripts/check_public_ws.py` with `async check(url, token, megabytes) -> tuple[bool, str]` and a CLI (`--url`, default `wss://manu.wiphk.com/ws`; `--megabytes`, default 4). It sends `{"type": "connectivity_check", "pad": "x" * N}` on a viewer socket, which the app answers with an `error` message ("Expected an image or knowledge-base message.") without changing any state.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_deploy_contabo.py`:

```python
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

from accessible_ai.__main__ import build_parser, check_hosted
from accessible_ai.server import Application
from accessible_ai.state import ResponseState

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy" / "contabo"
sys.path.insert(0, str(ROOT / "scripts"))
import check_public_ws  # noqa: E402


def unit_value(text, key):
    return [line.split("=", 1)[1] for line in text.splitlines() if line.startswith(key + "=")]


class ServiceFileTests(unittest.TestCase):
    def test_service_command_is_a_valid_hosted_command(self):
        unit = (DEPLOY / "accessible-ai.service").read_text(encoding="utf-8")
        command = shlex.split(unit_value(unit, "ExecStart")[0])
        self.assertEqual(command[:3], ["/opt/accessible-ai/.venv/bin/python", "-m", "accessible_ai"])
        options = build_parser().parse_args(command[3:])
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}):
            check_hosted(options)
        self.assertTrue(options.hosted and options.manual_camera_submit)
        self.assertEqual((options.host, options.port), ("127.0.0.1", 18765))
        self.assertEqual(options.public_url, "https://manu.wiphk.com")
        self.assertEqual(unit_value(unit, "ReadWritePaths"), [str(options.data_dir).replace("\\", "/")])
        self.assertEqual(unit_value(unit, "User"), ["accessible-ai"])
        self.assertIn("always", unit_value(unit, "Restart"))

    def test_health_unit_runs_the_health_script_every_minute(self):
        service = (DEPLOY / "accessible-ai-health.service").read_text(encoding="utf-8")
        timer = (DEPLOY / "accessible-ai-health.timer").read_text(encoding="utf-8")
        self.assertIn("/opt/accessible-ai/scripts/health_check.py", unit_value(service, "ExecStart")[0])
        self.assertEqual(unit_value(timer, "OnUnitActiveSec"), ["1min"])

    def test_env_example_holds_no_secrets(self):
        for line in (DEPLOY / "env.example").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                self.assertRegex(line, r"^[A-Z_]+=$", line)

    @unittest.skipUnless(shutil.which("bash"), "bash not available")
    def test_install_script_parses(self):
        subprocess.run(["bash", "-n", str(DEPLOY / "install.sh")], check=True)


class PublicCheckTests(unittest.IsolatedAsyncioTestCase):
    TOKEN = "public-check-token-1234"

    async def test_large_message_reaches_the_app_and_is_answered(self):
        app = Application(ResponseState(), None, token=self.TOKEN)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request,
                             max_size=14 * 1024 * 1024)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
        ok, report = await check_public_ws.check(url, self.TOKEN, 4)
        self.assertTrue(ok, report)
        self.assertNotIn(self.TOKEN, report)
        self.assertRegex(report, r"4 MB")

    async def test_wrong_token_fails_without_printing_it(self):
        app = Application(ResponseState(), None, token=self.TOKEN)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
        ok, report = await check_public_ws.check(url, "wrong-token-123456", 0.01)
        self.assertFalse(ok)
        self.assertNotIn("wrong-token-123456", report)
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m unittest tests.test_deploy_contabo -v`
Expected: `ModuleNotFoundError: No module named 'check_public_ws'`.

- [ ] **Step 3: Create `scripts/check_public_ws.py`**

```python
"""Check the hosted path end to end: open an authenticated viewer WebSocket and send a large
message, as a phone photo would. The app answers it with an error and changes nothing.

Reads ACCESSIBLE_AI_TOKEN from the environment and never prints it. This is the check that
failed on 2026-12-10, when large messages could not get through the PC tunnel.
"""

import argparse
import asyncio
import json
import os
import sys
import time

from websockets.asyncio.client import connect


async def check(url, token, megabytes):
    started = time.monotonic()
    label = f"{megabytes:g} MB"
    try:
        async with asyncio.timeout(90):
            async with connect(f"{url}?preview=1&token={token}", max_size=None,
                               open_timeout=20) as websocket:
                connected = time.monotonic() - started
                await websocket.send(json.dumps({"type": "connectivity_check",
                                                 "pad": "x" * int(megabytes * 1_000_000)}))
                while True:
                    message = json.loads(await websocket.recv())
                    if message.get("type") == "error":
                        break
    except TimeoutError:
        return False, f"{label}: no answer within 90s"
    except Exception as error:  # never include the URL: it carries the token
        return False, f"{label}: failed after {time.monotonic() - started:.1f}s ({type(error).__name__})"
    total = time.monotonic() - started
    return True, f"{label}: connected in {connected:.1f}s, answered in {total:.1f}s"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="wss://manu.wiphk.com/ws")
    parser.add_argument("--megabytes", type=float, default=4)
    options = parser.parse_args(argv)
    token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
    if not token:
        parser.error("Set ACCESSIBLE_AI_TOKEN in the environment.")
    ok, report = asyncio.run(check(options.url, token, options.megabytes))
    print(("OK   " if ok else "FAIL ") + report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Create the systemd files**

`deploy/contabo/accessible-ai.service`:

```ini
[Unit]
Description=Accessible AI (hosted, OpenRouter)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=accessible-ai
Group=accessible-ai
WorkingDirectory=/opt/accessible-ai
EnvironmentFile=/etc/accessible-ai/env
Environment=HOME=/var/lib/accessible-ai
Environment=PYTHONUNBUFFERED=1
Environment=PUPPETEER_CACHE_DIR=/opt/accessible-ai/.cache/puppeteer
Environment=ACCESSIBLE_AI_WHATSAPP_SKILL=/opt/accessible-ai/deploy/contabo/whatsapp/link.cjs
ExecStart=/opt/accessible-ai/.venv/bin/python -m accessible_ai --hosted --data-dir /var/lib/accessible-ai --manual-camera-submit --public-url https://manu.wiphk.com --host 127.0.0.1 --port 18765
Restart=always
RestartSec=3
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/accessible-ai
ProtectHome=yes

[Install]
WantedBy=multi-user.target
```

`deploy/contabo/accessible-ai-health.service`:

```ini
[Unit]
Description=Restart Accessible AI when it stops answering
After=accessible-ai.service

[Service]
Type=oneshot
EnvironmentFile=/etc/accessible-ai/env
ExecStart=/opt/accessible-ai/.venv/bin/python /opt/accessible-ai/scripts/health_check.py --state /var/lib/accessible-ai-health/restarts.json
```

`deploy/contabo/accessible-ai-health.timer`:

```ini
[Unit]
Description=Check Accessible AI every minute

[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
```

`deploy/contabo/env.example`:

```
# Copy to /etc/accessible-ai/env (owner root, mode 0600) and fill in. Never commit the real file.
ACCESSIBLE_AI_TOKEN=
OPENROUTER_API_KEY=
# Optional: OPENROUTER_MODEL=qwen/qwen4-max
```

- [ ] **Step 5: Create `deploy/contabo/install.sh`**

```bash
#!/usr/bin/env bash
# Install or update the hosted app on this server. Run as root after unpacking the code
# into /opt/accessible-ai. Safe to run again. It does not start, stop or enable anything.
set -euo pipefail
APP=/opt/accessible-ai
DATA=/var/lib/accessible-ai

[ "$(id -u)" = 0 ] || { echo "Run as root." >&2; exit 1; }
[ -f "$APP/pyproject.toml" ] || { echo "Unpack the code into $APP first." >&2; exit 1; }

id accessible-ai >/dev/null 2>&1 ||
  useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin accessible-ai
install -d -o accessible-ai -g accessible-ai -m 0700 "$DATA"
install -d -o root -g root -m 0755 /etc/accessible-ai /var/lib/accessible-ai-health
[ -f /etc/accessible-ai/env ] ||
  install -o root -g root -m 0600 "$APP/deploy/contabo/env.example" /etc/accessible-ai/env

python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --quiet --upgrade pip
"$APP/.venv/bin/pip" install --quiet "$APP"
(cd "$APP/deploy/contabo/whatsapp" &&
  PUPPETEER_CACHE_DIR="$APP/.cache/puppeteer" npm ci --omit=dev --no-audit --no-fund)

chown -R root:root "$APP"
chmod -R a+rX "$APP"
install -m 0644 "$APP/deploy/contabo/accessible-ai.service" \
  "$APP/deploy/contabo/accessible-ai-health.service" \
  "$APP/deploy/contabo/accessible-ai-health.timer" /etc/systemd/system/
systemctl daemon-reload
echo "Installed. Fill in /etc/accessible-ai/env, then:"
echo "  systemctl enable --now accessible-ai accessible-ai-health.timer"
```

- [ ] **Step 6: Run the deploy tests and see them pass**

Run: `python -m unittest tests.test_deploy_contabo -v`
Expected: all pass (`test_install_script_parses` runs when Git Bash is on PATH).

- [ ] **Step 7: Update the docs**

- `deploy/contabo/README.md`: add a section at the top, **"Hosted app (from 2026-12-10)"**, explaining that the app now runs on the server as `accessible-ai.service` and the reverse-SSH connector is the rollback path. Include: why (one paragraph: the 2026-12-10 VPN route and single-tunnel problem), the layout (`/opt/accessible-ai`, `/var/lib/accessible-ai`, `/etc/accessible-ai/env`), how to ship code (`git archive --format=tar HEAD | ssh contabo "sudo tar -x -C /opt/accessible-ai"` then `ssh contabo sudo bash /opt/accessible-ai/deploy/contabo/install.sh`), how to link WhatsApp (`sudo -u accessible-ai env ACCESSIBLE_AI_WHATSAPP_AUTH=/var/lib/accessible-ai/whatsapp-auth PUPPETEER_CACHE_DIR=/opt/accessible-ai/.cache/puppeteer node /opt/accessible-ai/deploy/contabo/whatsapp/link.cjs`), logs (`journalctl -u accessible-ai`, `journalctl -u accessible-ai-health`), the public check (`python scripts/check_public_ws.py`), and rollback (stop and disable the service and timer, run `scripts/host_contabo.py` on the PC).
- `README.md`: in the hosting section, say the stable hosted app runs on Contabo with OpenRouter only and point to `deploy/contabo/README.md`; keep the PC instructions for local use.
- `AGENTS.md`: in the code map add `accessible_ai/logs.py`, `scripts/health_check.py`, `scripts/check_public_ws.py`, `deploy/contabo/` (service files, `install.sh`, `whatsapp/`), and the `--hosted` and `--data-dir` flags. In "Safety and operations" add: the hosted app stores photos, chats, the knowledge base and the WhatsApp session on the Contabo server under `/var/lib/accessible-ai`; never copy `/etc/accessible-ai/env`; do not restart or redeploy the server service without the user's direction.

- [ ] **Step 8: Run the full suite**

Run: `python -m unittest discover -s tests -v` and, in `web-ui/`, `npm test`.
Expected: all pass.

- [ ] **Step 9: Hand back to the coordinator.** Suggested message: `Add Contabo service files, install script, public check and docs`.

---

### Task 8: Rollout (coordinator only, gated)

Not for subagents. Each **Gate** needs Nurassyl's explicit go-ahead in a separate message.

- [ ] **8.1 Gate: install on the shared Contabo server.** Check `ssh contabo` has root or sudo, `python3-venv` is installed, and Chromium's libraries are present; install missing packages with `apt-get` (list them to Nurassyl first). Ship the code with `git archive` and run `install.sh`. Nothing starts.
- [ ] **8.2 Secrets.** Write `/etc/accessible-ai/env` from the PC's environment through a pipe, never echoing values: `ACCESSIBLE_AI_TOKEN` (same token as today, so phone links keep working) and `OPENROUTER_API_KEY`. Confirm only that each variable is non-empty.
- [ ] **8.3 Dry run.** On the server, run the app with `--hosted --demo --data-dir /tmp/aa-demo --port 18780` as `accessible-ai`, forward the port over SSH, run `scripts/check_public_ws.py --url ws://127.0.0.1:<forwarded>/ws --megabytes 4`, open the page, then stop it and delete `/tmp/aa-demo`.
- [ ] **8.4 Gate: link WhatsApp.** Run `link.cjs` over SSH and show Nurassyl the QR; he scans it.
- [ ] **8.5 Gate: Worker deploy for the resized-photo pages.** `cd deploy && npx wrangler deploy` with the unchanged config (`DESKTOP_ORIGIN=https://manu-relay.wiphk.com`). Check `https://manu.wiphk.com/phone-camera.html` contains `photo-resize.js`.
- [ ] **8.6 Gate: cutover.** Stop the PC host (the `host_contabo.py` process tree: the Python app and its `ssh -R` child), confirm port 18765 on the server is free, copy `.runtime/photos/`, `knowledge.json` and `whatsapp-recipients.json` into `/var/lib/accessible-ai` (owner `accessible-ai`), then `systemctl enable --now accessible-ai accessible-ai-health.timer`.
- [ ] **8.7 Verify.** `scripts/check_public_ws.py` (4 MB through `manu.wiphk.com`) passes; `journalctl -u accessible-ai` shows timestamped open/close lines; the health timer logs "healthy"; Nurassyl snaps a photo with both phones and it appears in the gallery; one OpenRouter answer completes (his action, it costs money).
- [ ] **8.8 Rollback if needed:** `systemctl disable --now accessible-ai accessible-ai-health.timer`, then run `scripts/host_contabo.py` on the PC.
