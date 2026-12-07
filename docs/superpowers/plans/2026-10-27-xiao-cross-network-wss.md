# XIAO Cross-Network `wss://` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the XIAO send a photo over `wss://` from a phone hotspot to the Accessible AI app on the campus-Wi-Fi PC, with a shared access token, verified TLS, and the existing one-buzz/two-buzz/error motor signals.

**Architecture:** The app keeps its existing `/ws` protocol and adds an optional `ACCESSIBLE_AI_TOKEN` check. A Cloudflare Quick Tunnel gives the loopback app an outbound-only public HTTPS/WSS origin. The firmware stores `tls` and `token` settings, syncs its clock over SNTP, and connects with `beginSslWithCA` using the GTS Root R4 and ISRG Root X1 roots. The existing Worker path preserves the token query so the stable `manu.wiphk.com` hostname also works.

**Tech Stack:** Python 3.11+ (`websockets` 16.1.1), Windows PowerShell, Node.js (Worker tests), Arduino ESP32 core 3.3.12, board `XIAO_ESP32S3`, OPI PSRAM, WebSockets 2.7.2, ArduinoJson 7.4.3.

## Global Constraints

- Run firmware builds from the repository root with `.runtime\arduino-libraries`:
  `C:\Users\nuras\AppData\Local\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe`.
- Board FQBN: `esp32:esp32:XIAO_ESP32S3:PSRAM=opi`.
- Never print, commit, or put the Wi-Fi password or `ACCESSIBLE_AI_TOKEN` in a file, command line, log, or chat.
- Do not run `scripts/host_cloudflare.py` and do not deploy or change DNS unless the user explicitly authorizes it. The live test uses a direct `cloudflared` Quick Tunnel instead.
- Test the app with `--demo --no-desktop` first; no model calls and no desktop hooks.
- Keep the 1-second camera/Wi-Fi gap and do not disable brownout detection.
- Do not commit or push unless the user explicitly asks. The commit steps below are conditional; leave changes uncommitted otherwise.
- The XIAO uses 2.4 GHz Wi-Fi only.
- The LiPo stays disconnected; the build stays on USB power.

## Setup

- [ ] **Step 1: Install test dependencies**

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test]" pyserial
```

Expected: `httpx`, `playwright`, and `pyserial` install successfully. The browser E2E later tries Edge or Chrome first, so no Playwright browser download is required unless both are missing.

- [ ] **Step 2: Record the baseline**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_pipeline -v
node --test deploy/worker.test.mjs
```

Expected: the pipeline tests pass and the four existing Worker tests pass. If the baseline fails, stop and report it before changing code.

---

### Task 1: Server token authentication

**Files:**
- Modify: `accessible_ai/server.py`
- Modify: `accessible_ai/__main__.py`
- Test: `tests/test_server.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `ACCESSIBLE_AI_TOKEN` from the process environment.
- Produces:
  - `Application(state, provider, capture=None, prompt=DEFAULT_PROMPT, token="")`
  - `Application.is_authorized(request) -> bool`
  - `validate_access_token(value: str) -> str` (raises `ValueError`)
  - `access_token() -> str` (reads `ACCESSIBLE_AI_TOKEN`)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_server.py`:

```python
from websockets.exceptions import InvalidStatus
```

Add this class after `ServerTests`:

```python
class AuthenticatedServerTests(unittest.IsolatedAsyncioTestCase):
    TOKEN = "correct-token-1234"

    async def asyncSetUp(self):
        self.provider = AsyncMock()
        self.provider.generate.return_value = "Image answer"
        self.state = ResponseState()
        self.app = Application(self.state, self.provider, token=self.TOKEN)
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/ws"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        if self.app.job:
            await self.app.job

    async def test_missing_token_is_rejected(self):
        with self.assertRaises(InvalidStatus) as raised:
            async with connect(self.url):
                pass
        self.assertEqual(raised.exception.response.status_code, 401)

    async def test_wrong_token_is_rejected(self):
        with self.assertRaises(InvalidStatus) as raised:
            async with connect(self.url + "?token=wrong-token-1234"):
                pass
        self.assertEqual(raised.exception.response.status_code, 401)

    async def test_query_token_is_accepted(self):
        async with connect(self.url + "?token=" + self.TOKEN) as websocket:
            self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")

    async def test_bearer_token_is_accepted(self):
        async with connect(
            self.url,
            additional_headers={"Authorization": "Bearer " + self.TOKEN},
        ) as websocket:
            self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")

    async def test_page_with_token_query_is_served(self):
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"http://127.0.0.1:{self.port}/?token={self.TOKEN}"
            )
            self.assertEqual(response.status_code, 200)
```

Add to `tests/test_cli.py`:

```python
from accessible_ai.__main__ import validate_access_token, validate_public_url
```

Add this class:

```python
class AccessTokenTests(unittest.TestCase):
    def test_empty_token_keeps_local_mode(self):
        self.assertEqual(validate_access_token(""), "")

    def test_short_or_unsafe_tokens_are_rejected(self):
        for value in ("short", "x" * 15, "bad token", "bad/token", "bad?token", "tökén"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_access_token(value)

    def test_url_safe_token_is_returned(self):
        value = "A" * 16 + "-_09"
        self.assertEqual(validate_access_token(value), value)
```

- [ ] **Step 2: Run the tests to verify they fail**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_server tests.test_cli -v
```

Expected: `Application.__init__` rejects the unexpected `token` keyword and `validate_access_token` cannot be imported.

- [ ] **Step 3: Implement the server check**

In `accessible_ai/server.py`, add imports:

```python
import hmac
from urllib.parse import parse_qs, urlsplit
```

Change the constructor:

```python
    def __init__(self, state, provider, capture=None, prompt=DEFAULT_PROMPT, token=""):
        self.state, self.provider = state, provider
        self.capture, self.prompt, self.token = capture, prompt, token
        self.clients = set()
        self.job = None
```

Add these methods before `http_request`:

```python
    def is_authorized(self, request):
        if not self.token:
            return True
        header = request.headers.get("Authorization", "")
        provided = header[7:].strip() if header.startswith("Bearer ") else ""
        if not provided:
            query = parse_qs(urlsplit(request.path).query)
            provided = (query.get("token") or [""])[0]
        return hmac.compare_digest(provided, self.token)
```

Replace the first three lines of `http_request` with:

```python
    def http_request(self, connection, request):
        path = urlsplit(request.path).path
        if path == "/ws" and request.headers.get("Upgrade", "").lower() == "websocket":
            if not self.is_authorized(request):
                return connection.respond(HTTPStatus.UNAUTHORIZED, "Unauthorized\n")
            return None
        if path not in {"/", "/index.html"}:
            return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
```

The rest of `http_request` is unchanged.

- [ ] **Step 4: Implement the CLI token loader**

In `accessible_ai/__main__.py`, add imports:

```python
import os
import re
```

Add these functions before `validate_public_url`:

```python
TOKEN_MIN_LENGTH = 16
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def validate_access_token(value):
    if not value:
        return ""
    if len(value) < TOKEN_MIN_LENGTH or not TOKEN_PATTERN.fullmatch(value):
        raise ValueError(
            "ACCESSIBLE_AI_TOKEN must be at least 16 URL-safe characters "
            "(A-Z, a-z, 0-9, -, _)."
        )
    return value


def access_token():
    return validate_access_token(os.environ.get("ACCESSIBLE_AI_TOKEN", ""))
```

In `run(options)`, change the `Application` construction to:

```python
    app = Application(state, provider, prompt=options.prompt, token=options.token)
```

In `main()`, immediately after `options = parser.parse_args()`, add:

```python
    try:
        options.token = access_token()
    except ValueError as error:
        parser.error(str(error))
```

Do not add a `--token` CLI option; the environment variable is the only source so the secret does not appear in a process listing.

- [ ] **Step 5: Run the tests to verify they pass**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_server tests.test_cli -v
```

Expected: all server and CLI tests pass, including the five new authentication tests and the three new token-validation tests.

- [ ] **Step 6: Commit (only if the user has authorized commits)**

```powershell
git add accessible_ai/server.py accessible_ai/__main__.py tests/test_server.py tests/test_cli.py
git commit -m "feat: require an access token for hosted /ws"
```

---

### Task 2: Phone page sends the token

**Files:**
- Modify: `accessible_ai/web/index.html`
- Modify: `tests/e2e_browser.py`
- Modify: `tests/e2e_proxy.py`

**Interfaces:**
- Consumes: `?token=` in the page URL and `ACCESSIBLE_AI_TOKEN` in the test process environment.
- Produces: the page connects to `ws(s)://<host>/ws?token=<value>`.

- [ ] **Step 1: Make the browser test token-aware first**

In `tests/e2e_browser.py`, add imports:

```python
import os
from urllib.parse import quote
```

Replace:

```python
        cls.base_url = f"http://127.0.0.1:{port}/"
```

with:

```python
        token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        cls.base_url = f"http://127.0.0.1:{port}/" + (
            f"?token={quote(token)}" if token else ""
        )
```

In `tests/e2e_proxy.py`, add:

```python
from urllib.parse import quote, urlsplit, urlunsplit
```

Replace:

```python
        cls.base_url = f"http://127.0.0.1:{port}/"
```

with:

```python
        token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        cls.base_url = f"http://127.0.0.1:{port}/" + (
            f"?token={quote(token)}" if token else ""
        )
```

The tunnel must point at the app origin, not at a page URL that now contains
`?token=…`. Replace the tunnel start with:

```python
        app = urlsplit(cls.base_url)
        app_origin = urlunsplit((app.scheme, app.netloc, app.path, "", ""))
        tunnel = start_managed(
            [connector(), "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", app_origin],
            env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", creationflags=flags,
        )
```

Passing a query in cloudflared's `--url` breaks the WebSocket path; the
boundary probe (direct app, direct tunnel, local Worker) confirmed that the
clean origin works with the token.

- [ ] **Step 2: Run the browser test with a token to verify it fails**

```powershell
$env:ACCESSIBLE_AI_TOKEN = 'test-token-1234567890'
.\.venv\Scripts\python.exe tests\e2e_browser.py
```

Expected: the page stays `Disconnected`/`Connection failed` because the app requires the token but the page does not send it yet. Remove the variable afterwards:

```powershell
Remove-Item Env:\ACCESSIBLE_AI_TOKEN
```

- [ ] **Step 3: Implement the page token**

In `accessible_ai/web/index.html`, add this line at the start of the script's `connect()` data area, next to the other `const` declarations:

```javascript
  const accessToken = new URLSearchParams(location.search).get('token') || '';
```

Replace:

```javascript
    socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
```

with:

```javascript
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    const query = accessToken ? `?token=${encodeURIComponent(accessToken)}` : '';
    socket = new WebSocket(`${scheme}://${location.host}/ws${query}`);
```

- [ ] **Step 4: Run the browser test with and without a token**

```powershell
$env:ACCESSIBLE_AI_TOKEN = 'test-token-1234567890'
.\.venv\Scripts\python.exe tests\e2e_browser.py
Remove-Item Env:\ACCESSIBLE_AI_TOKEN
.\.venv\Scripts\python.exe tests\e2e_browser.py
```

Expected: both runs pass. The token run exercises the `?token=` page path; the second preserves local tokenless behavior.

- [ ] **Step 5: Run the optional proxy test with a token**

```powershell
$env:ACCESSIBLE_AI_TOKEN = 'test-token-1234567890'
.\.venv\Scripts\python.exe tests\e2e_proxy.py
Remove-Item Env:\ACCESSIBLE_AI_TOKEN
```

Expected: pass. This proves the page → local Worker → Quick Tunnel → app path carries the token. If `cloudflared` or outbound connectivity is unavailable, record the environment failure and continue; do not treat it as a code failure.

- [ ] **Step 6: Commit (only if the user has authorized commits)**

```powershell
git add accessible_ai/web/index.html tests/e2e_browser.py tests/e2e_proxy.py
git commit -m "feat: pass the access token from the phone page"
```

---

### Task 3: Worker preserves the token query

**Files:**
- Modify: `deploy/worker.mjs`
- Test: `deploy/worker.test.mjs`

**Interfaces:**
- Consumes: `DESKTOP_ORIGIN`, an `https://<name>.trycloudflare.com` origin.
- Produces: the upstream request keeps the original query string (`/ws?token=…`).

- [ ] **Step 1: Update the failing Worker test**

In `deploy/worker.test.mjs`, replace the proxy test's request and assertion:

```javascript
test('websocket route proxies the upgrade without buffering or forwarding cookies', async () => {
  const upgrade = { status: 101, webSocket: {} };
  const upstream = mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(String(url), 'https://desktop-test.trycloudflare.com/ws?token=test-token');
    assert.equal(options.headers.get('Upgrade'), 'websocket');
    assert.equal(options.headers.get('Cookie'), null);
    assert.equal(options.headers.get('Host'), 'desktop-test.trycloudflare.com');
    return upgrade;
  });
  try {
    const response = await worker.fetch(new Request('https://manu.wiphk.com/ws?token=test-token', { headers: { Upgrade: 'websocket', Cookie: 'private=1' } }), { DESKTOP_ORIGIN: 'https://desktop-test.trycloudflare.com' });
    assert.equal(response, upgrade);
    assert.equal(upstream.mock.calls.length, 1);
  } finally {
    upstream.mock.restore();
  }
});
```

- [ ] **Step 2: Run the test to verify it fails**

```powershell
node --test deploy\worker.test.mjs
```

Expected: failure showing `https://desktop-test.trycloudflare.com/ws` without `?token=test-token`.

- [ ] **Step 3: Fix the upstream URL**

In `deploy/worker.mjs`, replace:

```javascript
      const upstream = new URL('/ws', env.DESKTOP_ORIGIN);
```

with:

```javascript
      const upstream = new URL(request.url);
      upstream.protocol = 'https:';
      upstream.host = new URL(env.DESKTOP_ORIGIN).host;
      upstream.pathname = '/ws';
```

`new URL(request.url)` keeps the query string; setting the protocol, host, and pathname leaves `search` intact. The existing `headers.set('Host', upstream.host)` and the origin allowlist stay unchanged.

- [ ] **Step 4: Run the test to verify it passes**

```powershell
node --test deploy\worker.test.mjs
```

Expected: all Worker tests pass.

- [ ] **Step 5: Commit (only if the user has authorized commits)**

```powershell
git add deploy/worker.mjs deploy/worker.test.mjs
git commit -m "fix: forward the /ws query string through the Worker"
```

---

### Task 4: Hosting launcher requires the token

**Files:**
- Modify: `scripts/host_cloudflare.py`
- Test: `tests/test_hosting.py`

**Interfaces:**
- Consumes: `ACCESSIBLE_AI_TOKEN` (16–128 URL-safe characters).
- Produces: `access_token(environ=None) -> str`; the app child receives the token, and the tunnel/deploy children do not.

- [ ] **Step 1: Write the failing launcher tests**

In `tests/test_hosting.py`, change the import to include `access_token`:

```python
from scripts.host_cloudflare import access_token, origin_healthy, probe_origin, start_with_output, stop, wait_for_connector
```

Add this class:

```python
class AccessTokenTests(unittest.TestCase):
    def test_missing_token_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "ACCESSIBLE_AI_TOKEN"):
            access_token({})

    def test_short_or_unsafe_token_is_rejected(self):
        for value in ("short", "x" * 15, "bad token", "bad/token", "bad?token"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(RuntimeError, "ACCESSIBLE_AI_TOKEN"):
                    access_token({"ACCESSIBLE_AI_TOKEN": value})

    def test_valid_token_is_returned(self):
        value = "A" * 16 + "-_09"
        self.assertEqual(access_token({"ACCESSIBLE_AI_TOKEN": value}), value)
```

- [ ] **Step 2: Run the tests to verify they fail**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_hosting -v
```

Expected: `access_token` cannot be imported.

- [ ] **Step 3: Implement the launcher check and environment split**

In `scripts/host_cloudflare.py`, add constants near `HOSTNAME`:

```python
TOKEN_MIN_LENGTH = 16
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
```

Add this function near the other helpers:

```python
def access_token(environ=None):
    environment = os.environ if environ is None else environ
    token = environment.get("ACCESSIBLE_AI_TOKEN", "")
    if not token:
        raise RuntimeError("Set ACCESSIBLE_AI_TOKEN to a long random value before hosting.")
    if len(token) < TOKEN_MIN_LENGTH or not TOKEN_PATTERN.fullmatch(token):
        raise RuntimeError(
            "ACCESSIBLE_AI_TOKEN must be at least 16 URL-safe characters "
            "(A-Z, a-z, 0-9, -, _)."
        )
    return token
```

In `main()`, after `require_free_port()` and before `connector()`, add:

```python
        token = access_token()
```

Replace the environment block:

```python
        environment = os.environ.copy()
        for name in tuple(environment):
            if name.startswith("CLOUDFLARE_API_TOKEN"):
                environment.pop(name)
        environment.pop("TUNNEL_TOKEN", None)
        environment["PYTHONIOENCODING"] = "utf-8"
```

with:

```python
        environment = os.environ.copy()
        for name in tuple(environment):
            if name.startswith("CLOUDFLARE_API_TOKEN") or name in {"TUNNEL_TOKEN", "ACCESSIBLE_AI_TOKEN"}:
                environment.pop(name)
        environment["PYTHONIOENCODING"] = "utf-8"
        app_environment = environment.copy()
        app_environment["ACCESSIBLE_AI_TOKEN"] = token
```

Change the app start to use the app environment:

```python
        app = start_with_output(command, cwd=ROOT, env=app_environment, creationflags=0x08000000 if os.name == "nt" else 0)
```

Keep the tunnel start on `env=environment` so it does not inherit the access token.

For the deploy environment, remove the access token:

```python
        deploy_environment = os.environ.copy()
        deploy_environment.pop("ACCESSIBLE_AI_TOKEN", None)
        deploy_environment["CI"] = "true"
        deploy_environment["WRANGLER_SEND_METRICS"] = "false"
```

After the deployment succeeds and before the final "Starting …" print, add:

```python
        print("Hosted page: append ?token=<your ACCESSIBLE_AI_TOKEN>. The XIAO uses the same value.", flush=True)
```

Do not print the token itself.

- [ ] **Step 4: Run the tests to verify they pass**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_hosting -v
```

Expected: all hosting tests pass.

- [ ] **Step 5: Commit (only if the user has authorized commits)**

```powershell
git add scripts/host_cloudflare.py tests/test_hosting.py
git commit -m "feat: require an access token for public hosting"
```

---

### Task 5: Provisioner supports TLS, token, and keep-Wi-Fi

**Files:**
- Modify: `scripts/provision_xiao_wifi.py`
- Test: `tests/test_provisioning.py` (create)

**Interfaces:**
- Produces: `provisioning_commands(ssid, password, host, port, secure, token) -> list[tuple[str, str]]`.
- Firmware commands produced: `wifi …`, `server …`, `port …`, `tls on|off`, `token …`.

- [ ] **Step 1: Write the failing provisioner tests**

Create `tests/test_provisioning.py`:

```python
import unittest

from scripts.provision_xiao_wifi import provisioning_commands


class ProvisioningCommandTests(unittest.TestCase):
    def test_secure_commands_include_tls_and_token(self):
        commands = provisioning_commands(
            "hotspot", "password123", "example.trycloudflare.com", 443, True, "A" * 16
        )
        self.assertEqual([command for command, _ in commands], [
            "wifi hotspot|password123\n",
            "server example.trycloudflare.com\n",
            "port 443\n",
            "tls on\n",
            "token AAAAAAAAAAAAAAAA\n",
        ])
        self.assertEqual([expected for _, expected in commands], [
            "OK Wi-Fi saved",
            "OK server saved",
            "OK port saved",
            "OK tls on",
            "OK token saved",
        ])

    def test_keep_wifi_commands_skip_credentials(self):
        commands = provisioning_commands(
            "", "", "manu.wiphk.com", 443, True, "B" * 16
        )
        self.assertEqual([command for command, _ in commands], [
            "server manu.wiphk.com\n",
            "port 443\n",
            "tls on\n",
            "token BBBBBBBBBBBBBBBB\n",
        ])

    def test_plain_setup_does_not_send_tls_or_token(self):
        commands = provisioning_commands(
            "hotspot", "password123", "192.168.1.10", 8765, False, ""
        )
        self.assertEqual([command for command, _ in commands], [
            "wifi hotspot|password123\n",
            "server 192.168.1.10\n",
            "port 8765\n",
            "tls off\n",
        ])
```

- [ ] **Step 2: Run the tests to verify they fail**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_provisioning -v
```

Expected: `provisioning_commands` cannot be imported.

- [ ] **Step 3: Implement the command builder and flags**

In `scripts/provision_xiao_wifi.py`, add imports:

```python
import os
import re
```

Add constants and the builder after the docstring:

```python
TOKEN_MIN_LENGTH = 16
TOKEN_MAX_LENGTH = 128
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def provisioning_commands(ssid, password, host, port, secure, token):
    commands = []
    if ssid:
        commands.append((f"wifi {ssid}|{password}\n", "OK Wi-Fi saved"))
    if host:
        commands.extend((
            (f"server {host}\n", "OK server saved"),
            (f"port {port}\n", "OK port saved"),
            (f"tls {'on' if secure else 'off'}\n", f"OK tls {'on' if secure else 'off'}"),
        ))
        if token:
            commands.append((f"token {token}\n", "OK token saved"))
    return commands
```

Replace the argument definitions with:

```python
    parser.add_argument("--device-port", default="COM3")
    parser.add_argument("--ssid", help="Saved Wi-Fi SSID; required unless --keep-wifi")
    parser.add_argument("--host", help="Tunnel or PC host; omit for Wi-Fi-only setup")
    parser.add_argument("--server-port", type=int, help="Defaults to 443 with --secure, otherwise 8765")
    parser.add_argument("--secure", action="store_true", help="Use wss:// (TLS)")
    parser.add_argument("--token", action="store_true", help="Send the access token (ACCESSIBLE_AI_TOKEN or hidden prompt)")
    parser.add_argument("--keep-wifi", action="store_true", help="Leave the saved Wi-Fi credentials unchanged")
```

Replace the validation and password block with:

```python
    if args.keep_wifi:
        if not args.host:
            parser.error("--host is required with --keep-wifi")
        ssid = ""
        password = ""
    else:
        if not args.ssid:
            parser.error("--ssid is required unless --keep-wifi is used")
        if not 1 <= len(args.ssid.encode("utf-8")) <= 32:
            parser.error("SSID must be 1-32 bytes")
        ssid = args.ssid
        password = getpass("Hotspot password (hidden): ")
        if not 8 <= len(password.encode("utf-8")) <= 63 or "\n" in password or "\r" in password:
            parser.error("password must be 8-63 bytes and contain no newline")
    port = args.server_port if args.server_port is not None else (443 if args.secure else 8765)
    if not 1 <= port <= 65535:
        parser.error("server port must be 1-65535")
    if args.host and any(character in args.host for character in "\r\n| "):
        parser.error("host cannot contain a space, pipe, or newline")
    token = ""
    if args.token:
        if not args.host:
            parser.error("--token requires --host")
        token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        if not token:
            token = getpass("Access token (hidden): ")
        if not TOKEN_MIN_LENGTH <= len(token) <= TOKEN_MAX_LENGTH or not TOKEN_PATTERN.fullmatch(token):
            parser.error("token must be 16-128 URL-safe characters")
    if args.secure and not token:
        parser.error("--secure requires --token")
    if not ssid and not args.host:
        parser.error("nothing to provision")
```

Replace the `commands = [...]` block with:

```python
        commands = provisioning_commands(ssid, password, args.host, port, args.secure, token)
```

The existing loop that writes each command and checks the expected confirmation stays unchanged. The status read at the end stays unchanged.

- [ ] **Step 4: Run the tests to verify they pass**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_provisioning -v
```

Expected: all three provisioner tests pass.

- [ ] **Step 5: Commit (only if the user has authorized commits)**

```powershell
git add scripts/provision_xiao_wifi.py tests/test_provisioning.py
git commit -m "feat: provision wss and the access token over USB"
```

---

### Task 6: Firmware `wss://`, token, and clock sync

**Files:**
- Create: `firmware/camera_wifi_client/roots.h`
- Modify: `firmware/camera_wifi_client/camera_wifi_client.ino`

**Interfaces:**
- Consumes: Preferences keys `host`, `port`, `ssid`, `password`, `tls`, `token`.
- Produces: serial commands `tls on|off` and `token <value>|clear`; `status` reports `tls=`, `auth=`, `clock=`.
- Connects to: `wss://<host>:443/ws?token=…` with verified TLS, or plain `ws://<host>:<port>/ws`.

- [ ] **Step 1: Create `roots.h`**

Create `firmware/camera_wifi_client/roots.h` with this exact content:

```cpp
#pragma once

// Public roots for the Cloudflare endpoints used by this project:
// manu.wiphk.com (Worker) and *.trycloudflare.com (Quick Tunnel).
// Both currently chain to GTS Root R4 (Google Trust Services WE1).
// ISRG Root X1 is included so a Let's Encrypt rotation does not require an
// immediate rebuild. These are public certificates, not secrets.
static const char kRootCaPem[] =
    "-----BEGIN CERTIFICATE-----\n"
    "MIICCTCCAY6gAwIBAgINAgPlwGjvYxqccpBQUjAKBggqhkjOPQQDAzBHMQswCQYD\n"
    "VQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIG\n"
    "A1UEAxMLR1RTIFJvb3QgUjQwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAwMDAw\n"
    "WjBHMQswCQYDVQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2Vz\n"
    "IExMQzEUMBIGA1UEAxMLR1RTIFJvb3QgUjQwdjAQBgcqhkjOPQIBBgUrgQQAIgNi\n"
    "AATzdHOnaItgrkO4NcWBMHtLSZ37wWHO5t5GvWvVYRg1rkDdc/eJkTBa6zzuhXyi\n"
    "QHY7qca4R9gq55KRanPpsXI5nymfopjTX15YhmUPoYRlBtHci8nHc8iMai/lxKvR\n"
    "HYqjQjBAMA4GA1UdDwEB/wQEAwIBhjAPBgNVHRMBAf8EBTADAQH/MB0GA1UdDgQW\n"
    "BBSATNbrdP9JNqPV2Py1PsVq8JQdjDAKBggqhkjOPQQDAwNpADBmAjEA6ED/g94D\n"
    "9J+uHXqnLrmvT/aDHQ4thQEd0dlq7A/Cr8deVl5c1RxYIigL9zC2L7F8AjEA8GE8\n"
    "p/SgguMh1YQdc4acLa/KNJvxn7kjNuK8YAOdgLOaVsjh4rsUecrNIdSUtUlD\n"
    "-----END CERTIFICATE-----\n"
    "-----BEGIN CERTIFICATE-----\n"
    "MIIFazCCA1OgAwIBAgIRAIIQz7DSQONZRGPgu2OCiwAwDQYJKoZIhvcNAQELBQAw\n"
    "TzELMAkGA1UEBhMCVVMxKTAnBgNVBAoTIEludGVybmV0IFNlY3VyaXR5IFJlc2Vh\n"
    "cmNoIEdyb3VwMRUwEwYDVQQDEwxJU1JHIFJvb3QgWDEwHhcNMTUwNjA0MTEwNDM4\n"
    "WhcNMzUwNjA0MTEwNDM4WjBPMQswCQYDVQQGEwJVUzEpMCcGA1UEChMgSW50ZXJu\n"
    "ZXQgU2VjdXJpdHkgUmVzZWFyY2ggR3JvdXAxFTATBgNVBAMTDElTUkcgUm9vdCBY\n"
    "MTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAK3oJHP0FDfzm54rVygc\n"
    "h77ct984kIxuPOZXoHj3dcKi/vVqbvYATyjb3miGbESTtrFj/RQSa78f0uoxmyF+\n"
    "0TM8ukj13Xnfs7j/EvEhmkvBioZxaUpmZmyPfjxwv60pIgbz5MDmgK7iS4+3mX6U\n"
    "A5/TR5d8mUgjU+g4rk8Kb4Mu0UlXjIB0ttov0DiNewNwIRt18jA8+o+u3dpjq+sW\n"
    "T8KOEUt+zwvo/7V3LvSye0rgTBIlDHCNAymg4VMk7BPZ7hm/ELNKjD+Jo2FR3qyH\n"
    "B5T0Y3HsLuJvW5iB4YlcNHlsdu87kGJ55tukmi8mxdAQ4Q7e2RCOFvu396j3x+UC\n"
    "B5iPNgiV5+I3lg02dZ77DnKxHZu8A/lJBdiB3QW0KtZB6awBdpUKD9jf1b0SHzUv\n"
    "KBds0pjBqAlkd25HN7rOrFleaJ1/ctaJxQZBKT5ZPt0m9STJEadao0xAH0ahmbWn\n"
    "OlFuhjuefXKnEgV4We0+UXgVCwOPjdAvBbI+e0ocS3MFEvzG6uBQE3xDk3SzynTn\n"
    "jh8BCNAw1FtxNrQHusEwMFxIt4I7mKZ9YIqioymCzLq9gwQbooMDQaHWBfEbwrbw\n"
    "qHyGO0aoSCqI3Haadr8faqU9GY/rOPNk3sgrDQoo//fb4hVC1CLQJ13hef4Y53CI\n"
    "rU7m2Ys6xt0nUW7/vGT1M0NPAgMBAAGjQjBAMA4GA1UdDwEB/wQEAwIBBjAPBgNV\n"
    "HRMBAf8EBTADAQH/MB0GA1UdDgQWBBR5tFnme7bl5AFzgAiIyBpY9umbbjANBgkq\n"
    "hkiG9w0BAQsFAAOCAgEAVR9YqbyyqFDQDLHYGmkgJykIrGF1XIpu+ILlaS/V9lZL\n"
    "ubhzEFnTIZd+50xx+7LSYK05qAvqFyFWhfFQDlnrzuBZ6brJFe+GnY+EgPbk6ZGQ\n"
    "3BebYhtF8GaV0nxvwuo77x/Py9auJ/GpsMiu/X1+mvoiBOv/2X/qkSsisRcOj/KK\n"
    "NFtY2PwByVS5uCbMiogziUwthDyC3+6WVwW6LLv3xLfHTjuCvjHIInNzktHCgKQ5\n"
    "ORAzI4JMPJ+GslWYHb4phowim57iaztXOoJwTdwJx4nLCgdNbOhdjsnvzqvHu7Ur\n"
    "TkXWStAmzOVyyghqpZXjFaH3pO3JLF+l+/+sKAIuvtd7u+Nxe5AW0wdeRlN8NwdC\n"
    "jNPElpzVmbUq4JUagEiuTDkHzsxHpFKVK7q4+63SM1N95R1NbdWhscdCb+ZAJzVc\n"
    "oyi3B43njTOQ5yOf+1CceWxG1bQVs5ZufpsMljq4Ui0/1lvh+wjChP4kqKOJ2qxq\n"
    "4RgqsahDYVvTH9w7jXbyLeiNdd8XM2w9U/t7y0Ff/9yi0GE44Za4rF2LN9d11TPA\n"
    "mRGunUHBcnWEvgJBQl9nJEiU0Zsnvgc/ubhPgXRR4Xq37Z0j4r7g1SgEEzwxA57d\n"
    "emyPxgcYxn/eR44/KJ4EBs+lVDR3veyJm+kXQ99b21/+jh5Xos1AnX5iItreGCc=\n"
    "-----END CERTIFICATE-----\n";
```

- [ ] **Step 2: Add the firmware includes, constants, and state**

In `firmware/camera_wifi_client/camera_wifi_client.ino`, add `#include <time.h>` after `<Preferences.h>`, and add `#include "roots.h"` after the other includes:

```cpp
#include "esp_camera.h"
#include <ArduinoJson.h>
#include <Preferences.h>
#include <time.h>
#include <WebSocketsClient.h>
#include <WiFi.h>
#include <mbedtls/base64.h>

#include "roots.h"
```

Add to the constants:

```cpp
static constexpr uint32_t kClockRetryMs = 15000;
static constexpr time_t kEarliestValidTime = 1600000000;  // 2020-09-13
```

Add to the globals:

```cpp
bool useTls = false;
String token;
uint32_t lastClockAttempt = 0;
```

- [ ] **Step 3: Add the socket helpers**

Add these functions after `updateButton()` and before `cameraConfig()`:

```cpp
bool validToken(const String &value) {
  if (value.length() < 16 || value.length() > 128) return false;
  for (size_t index = 0; index < value.length(); ++index) {
    const char character = value[index];
    const bool letter = (character >= 'a' && character <= 'z') ||
                        (character >= 'A' && character <= 'Z');
    const bool digit = character >= '0' && character <= '9';
    if (!letter && !digit && character != '-' && character != '_') return false;
  }
  return true;
}

String socketPath() {
  String path = "/ws";
  if (!token.isEmpty()) {
    path += "?token=";
    path += token;
  }
  return path;
}

void resetSocket() {
  socketClient.disconnect();
  socketConnected = false;
  socketStarted = false;
}

void requestClockSync() {
  const uint32_t now = millis();
  if (lastClockAttempt != 0 && now - lastClockAttempt < kClockRetryMs) return;
  lastClockAttempt = now;
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  Serial.println("Syncing clock for TLS");
}

void startSocket() {
  const String path = socketPath();
  if (useTls) {
    socketClient.beginSslWithCA(serverHost.c_str(), serverPort, path.c_str(), kRootCaPem);
    Serial.printf("Connecting to wss://%s:%u/ws\n", serverHost.c_str(), serverPort);
  } else {
    socketClient.begin(serverHost.c_str(), serverPort, path.c_str(), "");
    Serial.printf("Connecting to ws://%s:%u/ws\n", serverHost.c_str(), serverPort);
  }
  socketClient.onEvent(onSocketEvent);
  socketClient.setReconnectInterval(5000);
  socketStarted = true;
}
```

`startSocket()` uses `onSocketEvent`, which is defined later in the file; the Arduino preprocessor generates prototypes, so this is valid. If the compiler complains, move `startSocket()` below `onSocketEvent()`.

- [ ] **Step 4: Report the new state**

Replace `printStatus()` with:

```cpp
void printStatus() {
  const bool clockReady = !useTls || time(nullptr) >= kEarliestValidTime;
  Serial.printf("camera=%s wifi=%s ws=%s pending=%s host=%s port=%u tls=%s auth=%s clock=%s free_psram=%u\n",
                cameraReady ? "ready" : "error",
                WiFi.status() == WL_CONNECTED ? "connected" : "disconnected",
                socketConnected ? "connected" : "disconnected",
                awaitingResult ? "yes" : "no", serverHost.c_str(), serverPort,
                useTls ? "on" : "off", token.isEmpty() ? "no" : "yes",
                clockReady ? "ok" : "waiting",
                static_cast<unsigned>(ESP.getFreePsram()));
  if (WiFi.status() == WL_CONNECTED)
    Serial.printf("ip=%s\n", WiFi.localIP().toString().c_str());
}
```

- [ ] **Step 5: Add the console commands**

Update the `help` line:

```cpp
    Serial.println("Commands: status, wifi <ssid>|<password>, server <host>, port <number>, tls on|off, token <value>|clear, capture, help");
```

In the `wifi`, `server`, and `port` branches, replace the repeated disconnect block:

```cpp
    socketClient.disconnect();
    socketConnected = false;
    socketStarted = false;
```

with:

```cpp
    resetSocket();
```

Add these branches before the `capture` branch:

```cpp
  } else if (line.startsWith("tls ")) {
    const String value = line.substring(4);
    if (value != "on" && value != "off") {
      Serial.println("ERR use tls on|off");
      return;
    }
    useTls = value == "on";
    preferences.putBool("tls", useTls);
    resetSocket();
    Serial.printf("OK tls %s\n", useTls ? "on" : "off");
  } else if (line.startsWith("token ")) {
    const String value = line.substring(6);
    if (value == "clear") {
      token = "";
      preferences.remove("token");
      resetSocket();
      Serial.println("OK token cleared");
      return;
    }
    if (!validToken(value)) {
      Serial.println("ERR token must be 16-128 URL-safe characters");
      return;
    }
    token = value;
    preferences.putString("token", token);
    resetSocket();
    Serial.println("OK token saved");  // Never echo the value.
```

- [ ] **Step 6: Load the settings and gate the socket on the clock**

In `setup()`, after `serverPort = preferences.getUShort("port", 8765);`, add:

```cpp
  useTls = preferences.getBool("tls", false);
  token = preferences.getString("token", "");
```

Replace the socket block in `loop()`:

```cpp
  if (WiFi.status() == WL_CONNECTED) {
    if (!socketStarted && !serverHost.isEmpty()) {
      socketClient.begin(serverHost.c_str(), serverPort, "/ws", "");
      socketClient.onEvent(onSocketEvent);
      socketClient.setReconnectInterval(5000);
      socketStarted = true;
      Serial.printf("Connecting to ws://%s:%u/ws\n", serverHost.c_str(), serverPort);
    }
    if (socketStarted) socketClient.loop();
  } else {
    if (socketStarted) {
      socketClient.disconnect();
      socketStarted = false;
      socketConnected = false;
    }
    if (!ssid.isEmpty() && millis() - lastWifiAttempt >= kWifiRetryMs)
      connectWifi();
  }
```

with:

```cpp
  if (WiFi.status() == WL_CONNECTED) {
    if (useTls && time(nullptr) < kEarliestValidTime) {
      requestClockSync();
    } else if (!socketStarted && !serverHost.isEmpty()) {
      startSocket();
    }
    if (socketStarted) socketClient.loop();
  } else {
    if (socketStarted) resetSocket();
    if (!ssid.isEmpty() && millis() - lastWifiAttempt >= kWifiRetryMs)
      connectWifi();
  }
```

- [ ] **Step 7: Log WebSocket errors**

At the top of `onSocketEvent()`, add:

```cpp
  if (type == WStype_ERROR) {
    Serial.println("WS error");
    return;
  }
```

- [ ] **Step 8: Compile the firmware**

Close the USB camera dashboard and any Serial Monitor first. Then:

```powershell
$cli = 'C:\Users\nuras\AppData\Local\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe'
& $cli compile --fqbn esp32:esp32:XIAO_ESP32S3:PSRAM=opi --libraries .runtime\arduino-libraries firmware\camera_wifi_client
```

Expected: a successful compile with no errors. If `beginSslWithCA` is unresolved, confirm `.runtime\arduino-libraries\WebSockets` is version 2.7.2 and that `--libraries` points at that directory.

- [ ] **Step 9: Upload and check the status**

```powershell
$cli = 'C:\Users\nuras\AppData\Local\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe'
& $cli upload --fqbn esp32:esp32:XIAO_ESP32S3:PSRAM=opi --port COM3 firmware\camera_wifi_client
```

Then read the status without printing any secret:

```powershell
.\.venv\Scripts\python.exe -c "import serial,time; s=serial.Serial('COM3',115200,timeout=1); time.sleep(2); s.reset_input_buffer(); s.write(b'status\n'); time.sleep(0.5); print(s.read_all().decode(errors='replace')); s.close()"
```

Expected: a line beginning `camera=ready`, with `tls=off` (or the previous value), `auth=no` (or the previous value), and `clock=` present. The status line must never contain the token.

- [ ] **Step 10: Commit (only if the user has authorized commits)**

```powershell
git add firmware/camera_wifi_client/roots.h firmware/camera_wifi_client/camera_wifi_client.ino
git commit -m "feat: add verified wss and token support to the XIAO firmware"
```

---

### Task 7: Hosted acceptance test accepts a token

**Files:**
- Modify: `tests/e2e_hosted.py`

**Interfaces:**
- Consumes: `--token` or `ACCESSIBLE_AI_TOKEN`.
- Produces: the page URL includes `?token=…`.

- [ ] **Step 1: Update the script**

In `tests/e2e_hosted.py`, add imports:

```python
import os
from urllib.parse import quote
```

Add the argument:

```python
    parser.add_argument("--token", help="Access token; defaults to ACCESSIBLE_AI_TOKEN")
```

After the existing URL validation and before `started = time.monotonic()`, add:

```python
    token = options.token or os.environ.get("ACCESSIBLE_AI_TOKEN", "")
    page_url = options.url
    if token:
        separator = "&" if "?" in options.url else "?"
        page_url = f"{options.url}{separator}token={quote(token)}"
```

Change:

```python
                response = page.goto(options.url, timeout=25000)
```

to:

```python
                response = page.goto(page_url, timeout=25000)
```

Do not print `page_url` or the token.

- [ ] **Step 2: Syntax-check the script**

```powershell
.\.venv\Scripts\python.exe -m py_compile tests\e2e_hosted.py
```

Expected: no output, exit code 0.

- [ ] **Step 3: Commit (only if the user has authorized commits)**

```powershell
git add tests/e2e_hosted.py
git commit -m "test: pass the access token to the hosted acceptance test"
```

Do not run `tests/e2e_hosted.py` on this task; it makes a real model request and requires an authorized deployment.

---

### Task 8: Documentation

**Files:**
- Modify: `firmware/camera_wifi_client/README.md`
- Modify: `README.md`
- Modify: `AGENTS.md`

- [ ] **Step 1: Update the firmware README**

Replace the "Network requirement" section with sections covering both paths and the token. Use this content as the base:

````markdown
## Network options

The XIAO uses 2.4 GHz Wi-Fi. The sketch supports two server modes:

- **Local plain `ws://<host>:<port>/ws`** — the PC and XIAO share a network, such as a phone hotspot that the PC has joined.
- **Cross-network `wss://<host>/ws?token=…` on port 443** — the XIAO uses a phone hotspot while the PC stays on campus Wi-Fi. The PC runs `cloudflared` (outbound only) and the app binds `127.0.0.1`.

Both modes send the same `{"type":"image","data":"<base64 JPEG>","prompt":""}` message. `wss` also sends the shared access token and verifies Cloudflare's certificate against the GTS Root R4 and ISRG Root X1 roots embedded in `roots.h`. The XIAO syncs its clock over SNTP after Wi-Fi connects, because certificate validity checks need the correct time.

## Access token

Hosting requires `ACCESSIBLE_AI_TOKEN` in the environment. Choose a long random URL-safe value (16–128 characters: `A-Z a-z 0-9 - _`) and keep it out of this repository, logs, and chat. The app refuses to start hosting without it. The XIAO stores the same value in Preferences; rotate it by setting a new value and re-running the provisioner.

`scripts/host_cloudflare.py` requires the variable. For a direct Quick Tunnel test, start the app and tunnel yourself:

```powershell
$env:ACCESSIBLE_AI_TOKEN = '<your token>'
.\.venv\Scripts\python.exe -m accessible_ai --demo --no-desktop --host 127.0.0.1
.\.runtime\cloudflared.exe tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:8765
```

Copy the `https://<name>.trycloudflare.com` URL printed by `cloudflared`, then provision the XIAO without re-entering the saved Wi-Fi password:

```powershell
.\.venv\Scripts\python.exe scripts\provision_xiao_wifi.py --device-port COM3 --keep-wifi --host <name>.trycloudflare.com --server-port 443 --secure --token
```

For the stable Worker path, run `scripts/host_cloudflare.py`, then provision with `--host manu.wiphk.com --server-port 443 --secure --token --keep-wifi`. Open the hosted page as `https://manu.wiphk.com/?token=<your token>`. The launcher redeploys the live Worker on every start.
````

Update the serial-command paragraph to include:

```text
`help`, `status`, `capture`, `wifi <ssid>|<password>`, `server <host>`, `port <number>`, `tls on|off`, and `token <value>|clear`.
```

`status` reports `tls=` and `auth=` but never the token.

Add these troubleshooting rows:

```markdown
| `ws=disconnected` with `tls=on` | Check the token, port 443, the tunnel URL, and `clock=ok`. `clock=waiting` means SNTP has not synced; the TLS certificate check will fail. |
| HTTP 401 on the phone page | Append `?token=<your ACCESSIBLE_AI_TOKEN>` to the page URL. |
| TLS fails after a certificate authority change | Update `roots.h` with the new root and reflash. |
```

Replace the Progress section with the actual results after the live test. Record the date, which path was tested (direct Quick Tunnel or Worker), whether the photo reached the app, and the observed buzzes. Never record the token, SSID, or password. If the test did not pass, record the failure and the remaining limitation instead of claiming success.

- [ ] **Step 2: Update `README.md`**

Change the opening line:

```markdown
For contributors and coding agents, see [AGENTS.md](AGENTS.md). The app is local-first; the optional public phone page requires a shared access token when hosted.
```

Change the local-access paragraph to distinguish local and hosted modes:

```markdown
Run from a normal terminal on your Windows desktop. The app prints its URLs. Use `127.0.0.1` on the computer; open the URL with your computer's LAN IP on your phone, on the same Wi-Fi. If Windows Firewall prompts, allow the app on your private network. In local mode there is no pairing or login: anyone who can reach the site can submit images and view responses while the desktop app is connected. When hosting, set `ACCESSIBLE_AI_TOKEN`; `/ws` rejects connections without it, and the page URL needs `?token=…`.
```

Change the `server.py` description:

```markdown
`server.py` serves the phone page and an optionally token-protected WebSocket on the same port.
```

Change the hosting paragraph:

```markdown
The phone page is deployed as the Cloudflare Worker `accessible-ai-manu`. Its static page can stay online when your PC is off. Image processing and typing require the desktop app and its connector to be running on the PC. The `/ws` Worker route forwards to that connector. Hosting requires `ACCESSIBLE_AI_TOKEN` (16–128 URL-safe characters); `/ws` rejects connections without it, and the hosted page URL needs `?token=…`.
```

In the hosting commands, add:

```powershell
$env:ACCESSIBLE_AI_TOKEN = '<long random value>'
```

before `python scripts/host_cloudflare.py`, and add:

```markdown
The launcher fails before downloading or deploying anything when the token is missing or invalid. It never prints the token.
```

Update the hosted acceptance test note:

```markdown
`tests/e2e_hosted.py` accepts `--token` or reads `ACCESSIBLE_AI_TOKEN` and appends the token to the page URL.
```

- [ ] **Step 3: Update `AGENTS.md`**

Change the wearable paragraph:

```markdown
A Seeed XIAO ESP32-S3 Sense wearable acts as another `/ws` client: on a button press it sends `{"type":"image","data":"<base64 JPEG>","prompt":""}` and buzzes on the status updates. It connects over plain `ws://` on a trusted LAN or `wss://` with `ACCESSIBLE_AI_TOKEN` when hosted. No server changes are needed for the image contract. `wearable-camera-report.html` has the parts list, schematic and build stages.
```

Change the safety bullet:

```markdown
- Local mode has no login or pairing: anyone who can reach the endpoint can submit an image and see the current answer. Hosted mode requires the shared `ACCESSIBLE_AI_TOKEN`; the page URL needs `?token=…`. The static page itself is public. Do not describe local mode as authenticated or private.
```

- [ ] **Step 4: Check the documentation for secrets**

```powershell
git diff -- firmware/camera_wifi_client/README.md README.md AGENTS.md
```

Expected: no tokens, SSIDs, passwords, or private addresses. The words `ACCESSIBLE_AI_TOKEN` and `<your token>` are placeholders, not values.

- [ ] **Step 5: Commit (only if the user has authorized commits)**

```powershell
git add firmware/camera_wifi_client/README.md README.md AGENTS.md
git commit -m "docs: document the cross-network wss setup"
```

---

### Task 9: Full verification and live XIAO test

**Files:**
- Modify: `firmware/camera_wifi_client/README.md` (Progress section with actual results)
- No production deployment.

**Execution note:** Steps 5–10 use `$origin`, `$app`, `$tunnel`, and `$monitor`. Run them in one PowerShell session, or write those values to `.runtime\live-state.json` and re-read them in later tool calls. The tool's shell does not preserve variables between separate calls.

- [ ] **Step 1: Run the full non-live test suite**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_pipeline -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test deploy\worker.test.mjs
```

Expected: all tests pass. The discovery run must not call a live model or install desktop hooks. If `tests/e2e_*` modules are picked up by discovery, confirm they are guarded as before; do not start native typing tests.

- [ ] **Step 2: Run the demo browser test with and without a token**

```powershell
.\.venv\Scripts\python.exe tests\e2e_browser.py
$env:ACCESSIBLE_AI_TOKEN = 'test-token-1234567890'
.\.venv\Scripts\python.exe tests\e2e_browser.py
Remove-Item Env:\ACCESSIBLE_AI_TOKEN
```

Expected: both pass.

- [ ] **Step 3: Confirm the hardware and upload the final firmware**

```powershell
[System.IO.Ports.SerialPort]::GetPortNames()
Get-Process | Where-Object { $_.ProcessName -match 'camera|arduino|python' } | Select-Object Id, ProcessName
```

Expected: `COM3` is present and no Serial Monitor or camera dashboard holds it. Then run Task 6 Steps 8–9 again if the firmware changed since the last upload.

- [ ] **Step 4: Set the persistent access token without printing it**

In PowerShell, if `ACCESSIBLE_AI_TOKEN` is already set, use it. Otherwise generate one, set it for the current shell, and persist it at the Windows user level:

```powershell
if (-not $env:ACCESSIBLE_AI_TOKEN) {
  $bytes = New-Object byte[] 32
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $env:ACCESSIBLE_AI_TOKEN = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
  [Environment]::SetEnvironmentVariable('ACCESSIBLE_AI_TOKEN', $env:ACCESSIBLE_AI_TOKEN, 'User')
}
if ($env:ACCESSIBLE_AI_TOKEN.Length -lt 16) { throw 'ACCESSIBLE_AI_TOKEN is too short' }
```

Do not echo the value. The user-level variable persists for future terminals; a current Claude Code session may need a restart before new shells inherit it.

- [ ] **Step 5: Start the demo app and the direct Quick Tunnel**

Run this in one PowerShell tool call so the environment and child processes share the token:

```powershell
New-Item -ItemType Directory -Force .runtime | Out-Null
$app = Start-Process -FilePath .\.venv\Scripts\python.exe -ArgumentList '-m','accessible_ai','--demo','--no-desktop','--host','127.0.0.1' -RedirectStandardOutput .runtime\live-app.out -RedirectStandardError .runtime\live-app.err -PassThru -WindowStyle Hidden
$tunnel = Start-Process -FilePath .\.runtime\cloudflared.exe -ArgumentList 'tunnel','--no-autoupdate','--protocol','http2','--url','http://127.0.0.1:8765' -RedirectStandardOutput .runtime\live-tunnel.out -RedirectStandardError .runtime\live-tunnel.err -PassThru -WindowStyle Hidden
$deadline = (Get-Date).AddSeconds(75); $origin = $null
while ((Get-Date) -lt $deadline -and -not $origin) {
  foreach ($path in @('.runtime\live-tunnel.out', '.runtime\live-tunnel.err')) {
    if (Test-Path $path) {
      $match = Select-String -Path $path -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
      if ($match) { $origin = $match.Matches[0].Value; break }
    }
  }
  Start-Sleep -Milliseconds 500
}
if (-not $origin) { throw 'No trycloudflare origin appeared. Check .runtime\live-tunnel.err.' }
$probe = Invoke-WebRequest -UseBasicParsing -Uri ($origin + '/') -TimeoutSec 15
if ($probe.StatusCode -ne 200) { throw "Tunnel page returned $($probe.StatusCode)" }
"origin=$origin app=$($app.Id) tunnel=$($tunnel.Id)"
```

Expected: `origin=https://<name>.trycloudflare.com app=<pid> tunnel=<pid>` and a 200 page. If the app printed an error, read `.runtime\live-app.err`; it will not contain the token.

- [ ] **Step 6: Provision the XIAO with the tunnel host and token**

```powershell
$originHost = ([Uri]$origin).Host
.\.venv\Scripts\python.exe scripts\provision_xiao_wifi.py --device-port COM3 --keep-wifi --host $originHost --server-port 443 --secure --token
```

Expected: `OK server saved`, `OK port saved`, `OK tls on`, `OK token saved`, then a `camera=ready … tls=on auth=yes …` status line. The token is not printed. `clock=waiting` is normal for the first few seconds; the firmware syncs after Wi-Fi reconnects.

- [ ] **Step 7: Start a local status monitor**

Create `.runtime/live-monitor.py` with:

```python
import asyncio
import json
import os

from websockets.asyncio.client import connect


async def main():
    token = os.environ["ACCESSIBLE_AI_TOKEN"]
    async with connect(f"ws://127.0.0.1:8765/ws?token={token}") as websocket:
        print("monitor connected", flush=True)
        async for raw in websocket:
            message = json.loads(raw)
            if message.get("type") != "status":
                continue
            print(
                f"phase={message.get('phase')} request_id={message.get('request_id')}",
                flush=True,
            )
            if message.get("phase") in {"ready", "error"}:
                return


asyncio.run(main())
```

Start it:

```powershell
$monitor = Start-Process -FilePath .\.venv\Scripts\python.exe -ArgumentList '.runtime\live-monitor.py' -RedirectStandardOutput .runtime\live-monitor.log -RedirectStandardError .runtime\live-monitor.err -PassThru -WindowStyle Hidden
"monitor=$($monitor.Id)"
```

Expected: `.runtime\live-monitor.log` shows `monitor connected` and `phase=idle`.

- [ ] **Step 8: Press the physical button and verify**

Wait about 20–30 seconds after provisioning so the XIAO reconnects, syncs its clock, and opens the WebSocket. Then ask the user to press **D1 once**.

Poll for up to 120 seconds:

```powershell
$deadline = (Get-Date).AddSeconds(120)
while ((Get-Date) -lt $deadline) {
  if (Test-Path .runtime\live-monitor.log) {
    $text = Get-Content .runtime\live-monitor.log -Raw
    if ($text -match 'phase=(ready|error)') { break }
  }
  Start-Sleep -Milliseconds 500
}
Get-Content .runtime\live-monitor.log
```

Expected: `phase=idle`, then `phase=generating`, then `phase=ready`. The user should feel **one short buzz** after `generating` and **two short buzzes** after `ready`. If the monitor shows `error`, read `.runtime\live-app.err` and the firmware `status`; the demo answer path should not produce an error.

- [ ] **Step 9: Check the firmware connection state if the monitor stays at idle**

Create `.runtime/live-status.py`:

```python
import time

import serial

with serial.Serial("COM3", 115200, timeout=1) as board:
    time.sleep(2)
    board.reset_input_buffer()
    deadline = time.time() + 45
    while time.time() < deadline:
        board.write(b"status\n")
        for _ in range(4):
            line = board.readline().decode(errors="replace").strip()
            if line:
                print(line, flush=True)
            if "ws=connected" in line:
                raise SystemExit(0)
        time.sleep(1)
raise SystemExit(1)
```

Run it:

```powershell
.\.venv\Scripts\python.exe .runtime\live-status.py
```

Expected: eventually `ws=connected`, with `tls=on auth=yes clock=ok`. If it stays disconnected, check `clock=waiting` (SNTP blocked), a token mismatch (re-provision with the same token), the tunnel process (`.runtime\live-tunnel.err`), and the serial `WS error` line. Opening the serial port may reset the XIAO; wait for it to reconnect before pressing again.

- [ ] **Step 10: Stop the test processes and clean up**

```powershell
Stop-Process -Id $app.Id,$tunnel.Id,$monitor.Id -Force -ErrorAction SilentlyContinue
Remove-Item .runtime\live-monitor.py,.runtime\live-monitor.log,.runtime\live-monitor.err,.runtime\live-status.py,.runtime\live-app.out,.runtime\live-app.err,.runtime\live-tunnel.out,.runtime\live-tunnel.err -ErrorAction SilentlyContinue
```

The app and tunnel are stopped; the Worker was never changed. The XIAO keeps the token and TLS settings for the next session, but the direct tunnel hostname is gone. To use the stable address, authorize `scripts/host_cloudflare.py` and re-provision with `manu.wiphk.com`.

- [ ] **Step 11: Record the result in the firmware README**

Update the Progress section with:

- The date and the path tested (direct Quick Tunnel).
- Whether the monitor observed `generating` and `ready`.
- The observed buzzes (one on accept, two on ready).
- Any remaining limitation: the tunnel hostname changes per session, the stable Worker path requires an authorized redeploy, and the token travels in the query string.

Do not record the token, SSID, password, or tunnel hostname if it could identify the setup; the random hostname is not secret, but keep the report focused on the result.

- [ ] **Step 12: Final review**

```powershell
git status --short
git diff --stat
```

Expected: only the intended files are modified. Do not commit unless the user authorizes it. Report the test results, the live-test outcome, and the remaining limitations.
