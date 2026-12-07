# XIAO cross-network `wss://` connection — design

Date: 2026-10-27
Status: implemented and live-tested 2026-10-28

## Goal

Let the Seeed XIAO ESP32-S3 Sense send a photo on its D1 button press to the
Accessible AI app running on this PC while:

- the XIAO is on a phone hotspot,
- the PC stays on the campus WPA2-Enterprise network with ProtonVPN,
- the public endpoint is authenticated, and
- the motor buzzes once when the photo is accepted, twice when the answer is
  ready, and long on any error.

The existing parking lot sketch only supports local plain `ws://`. The new
path must work across networks, so the firmware needs `wss://` support and the
app needs an access token.

## Non-goals

- Do not make the Windows PC join the phone hotspot.
- Do not change campus Wi-Fi, ProtonVPN, firewall, or DNS settings.
- Do not deploy or redeploy the live `manu.wiphk.com` Worker as part of the
  live test.
- Do not add a pairing UI to the phone page.
- Do not move the project off USB power or connect the LiPo.

## Current state

- `accessible_ai/server.py` serves `/ws` with no authentication.
- `accessible_ai/__main__.py` binds `0.0.0.0:8765` by default and accepts
  `--cert`/`--key` for local TLS.
- `deploy/worker.mjs` proxies `https://manu.wiphk.com/ws` to
  `DESKTOP_ORIGIN`, a temporary `*.trycloudflare.com` Quick Tunnel URL. It
  currently drops the request query string when it builds the upstream URL.
- `scripts/host_cloudflare.py` starts the app on `127.0.0.1`, starts a Quick
  Tunnel, probes it, and redeploys the Worker with the current origin.
- `scripts/provision_xiao_wifi.py` saves the SSID, password, host, and port on
  the XIAO over USB serial.
- `firmware/camera_wifi_client/camera_wifi_client.ino` connects with plain
  `ws://host:port/ws`, sends one base64 JPEG text frame, and buzzes from the
  status messages.

## Architecture

```
XIAO (phone hotspot)
  └─ wss://<host>/ws?token=… :443
       ├─ direct test:  <random>.trycloudflare.com  (Quick Tunnel)
       └─ stable path:  manu.wiphk.com              (Worker -> Quick Tunnel)
                            └─ cloudflared (outbound only)
                                 └─ Accessible AI app 127.0.0.1:8765
                                      └─ Codex / desktop typing (unchanged)
```

Both paths terminate at the same app. The tunnel is outbound-only, so no
inbound port is opened and the PC never leaves the campus network.

## Access token

- Environment variable: `ACCESSIBLE_AI_TOKEN`.
- Required by `scripts/host_cloudflare.py`; if unset or shorter than 16
  characters, hosting refuses to start. The token is passed to the child app
  through the inherited environment, never through argv and never printed.
- `accessible_ai/__main__.py` reads the variable (empty when unset) and passes
  it to `Application`.
- `Application` accepts `token=""`. When empty, `/ws` behaves exactly as today
  (local, trusted-network mode). When non-empty, the WebSocket upgrade is
  rejected with HTTP 401 unless the request presents the token as either:
  - `?token=<value>` in the query string, or
  - `Authorization: Bearer <value>`.
  Comparison uses `hmac.compare_digest`.
- The phone page reads `?token=` and appends it, URL-encoded, to its WebSocket
  URL. The page keeps the token in the address bar so reload/reconnect works;
  the limitation is documented.
- The XIAO stores the token in Preferences and sends it in the query string.
  Tokens are URL-safe: `A-Z a-z 0-9 - _`, 16–128 characters.
- The provisioner reads `ACCESSIBLE_AI_TOKEN` when `--token` is passed and it
  is set in the environment; otherwise it prompts with hidden input. It sends
  the value over USB serial and never prints it.

## Components

### `accessible_ai/server.py`

- `Application.__init__(state, provider, capture=None, prompt=DEFAULT_PROMPT,
  token="")`.
- Add `is_authorized(request)`:
  - return `True` when `self.token` is empty;
  - check `Authorization: Bearer` first, then the `token` query parameter;
  - use `hmac.compare_digest`.
- In `http_request`, parse the path with `urlsplit(request.path).path` (the
  raw `request.path` includes the query string, so an exact comparison would
  miss `/ws?token=…`). When the parsed path is `/ws` with a WebSocket upgrade
  and the request is not authorized, return
  `connection.respond(401, "Unauthorized\n")`. Authorized upgrades still
  return `None`, and the page routes still match.
- Leave the `/` page and all message handling unchanged.

### `accessible_ai/__main__.py`

- Read `ACCESSIBLE_AI_TOKEN` with `os.environ.get("ACCESSIBLE_AI_TOKEN", "")`.
- Reject at startup, with a clear error, if the value is set but shorter than
  16 characters or contains characters outside the URL-safe set.
- Pass `token=` to `Application`.
- Do not print the token.

### `accessible_ai/web/index.html`

- Read `token` from `location.search`.
- Build the socket URL as
  `ws(s)://location.host/ws` plus `?token=…` when present.
- Keep the existing disconnect/reconnect behavior.

### `deploy/worker.mjs`

- Build the upstream from the original request so the query string survives:
  `const upstream = new URL(request.url)`, set `protocol = "https:"`,
  `host` to the configured origin host, `pathname = "/ws"`; keep `search`.
- Keep the existing origin allowlist, cookie stripping, `Host` header, and
  503 behavior.

### `tests/e2e_hosted.py`

- Add an optional `--token` (or read `ACCESSIBLE_AI_TOKEN`) and append
  `?token=…` to the page URL so the hosted acceptance test can connect when
  the app requires authentication. Keep the existing no-pairing-UI assertion.

### `scripts/host_cloudflare.py`

- Require `ACCESSIBLE_AI_TOKEN` (length ≥ 16) before starting anything.
- Do not print it. Keep it in the child environment (the current code copies
  the environment and strips only `CLOUDFLARE_API_TOKEN*` and `TUNNEL_TOKEN`).
- Print a reminder that the public page needs `?token=<your token>` and the
  XIAO must be provisioned with the same value.

### `scripts/provision_xiao_wifi.py`

- Add `--secure` (store `tls on`) and `--token` (send `token <value>`).
- When `--secure` is set and `--server-port` is not given, use 443.
- Add `--keep-wifi` to skip the `wifi` command when the SSID and password
  are already saved. This is required for non-interactive re-provisioning
  when only the tunnel host changes; `--ssid` is optional in that mode.
- Validate the token charset and length before sending.
- Keep the hidden Wi-Fi password prompt and the no-print rule.

### Firmware

Files: `firmware/camera_wifi_client/camera_wifi_client.ino` and a new
`firmware/camera_wifi_client/roots.h`.

- Load `tls` (bool) and `token` (String) from Preferences.
- Console commands:
  - `tls on|off` — save and reconnect.
  - `token <value>` / `token clear` — validate the URL-safe charset, save, and
    reconnect; never echo the value.
- `status` prints `camera=`, `wifi=`, `ws=`, `pending=`, `host=`, `port=`,
  `tls=on|off`, `auth=yes|no`, and free PSRAM. It never prints the token.
- Connect:
  - TLS: `socketClient.beginSslWithCA(host, port, "/ws?token=…", kRootCaPem)`.
  - Plain: `socketClient.begin(host, port, "/ws?token=…", "")`.
- Before the first TLS connection, start SNTP with `configTime(0, 0,
  "pool.ntp.org", "time.google.com")` and wait until `time(nullptr)` is past
  a 2020 epoch. mbedTLS checks certificate validity dates; without a synced
  clock the Cloudflare certificate appears "not yet valid" and the handshake
  fails. The Wi-Fi main loop keeps running while the clock syncs.
- `roots.h` contains the GTS Root R4 PEM (verified against the live
  `manu.wiphk.com` and `trycloudflare.com` chains) and the ISRG Root X1 PEM as
  a fallback. Both are public certificates.
- Add `WStype_ERROR` logging; keep all capture, LED, and buzz behavior.
- Keep the 1-second camera/Wi-Fi gap and OPI PSRAM setting.

## Testing

1. `python -m unittest tests.test_server -v`
   - local mode without a token still connects;
   - token mode: missing token → 401, wrong token → 401, correct query token
     → connects, correct bearer token → connects.
2. `node --test deploy/worker.test.mjs`
   - the upstream URL keeps `?token=…`;
   - existing proxy and static-page tests pass.
3. `python -m unittest discover -s tests -v` (no live model calls).
4. `python tests/e2e_browser.py` (demo only, no provider).
5. Compile:
   `arduino-cli compile --fqbn esp32:esp32:XIAO_ESP32S3:PSRAM=opi --libraries .runtime\arduino-libraries firmware\camera_wifi_client`
6. Live demo test with the user's permission:
   - start `accessible_ai --demo --no-desktop --host 127.0.0.1` with
     `ACCESSIBLE_AI_TOKEN` set;
   - start `cloudflared tunnel --url http://127.0.0.1:8765` directly (not
     `host_cloudflare.py`);
   - upload the firmware on COM3;
   - set `ACCESSIBLE_AI_TOKEN` at the Windows user level without printing it,
     then use the same value for the app, tunnel test, monitor, and XIAO;
   - provision the XIAO with the tunnel host, port 443, `--secure --token
     --keep-wifi` so the saved Wi-Fi password is not re-entered;
   - press D1 and verify one buzz on accept, two on ready, and that the app
     received the JPEG (a local WebSocket monitor can observe `generating` →
     `ready`);
   - stop the app and tunnel afterwards.
7. Stable Worker path is implemented but not run until the user explicitly
   authorizes `scripts/host_cloudflare.py` and the Worker redeploy.

## Documentation

- `firmware/camera_wifi_client/README.md`: new cross-network section, exact
  provisioning commands for both paths, live test results, and limitations.
- `README.md`: hosting and `/ws` security wording.
- `AGENTS.md`: wearable and safety wording for the optional token.
- Never include the token, SSID, or password.

## Security and limitations

- The token travels in the WebSocket query string, so Cloudflare request logs
  and the hosted page URL can contain it.
- The public page is static without a token; the WebSocket and answer data are
  token-gated.
- The Quick Tunnel hostname changes on every restart; the direct path needs
  re-provisioning. The Worker path keeps `manu.wiphk.com` stable but redeploys
  the live Worker on every hosting start.
- Verified TLS depends on the embedded roots; a CA rotation requires a
  firmware rebuild.
- The LiPo remains disconnected; the build stays on USB power.

## Outcome (2026-10-28)

The direct Quick Tunnel path was tested end-to-end with the XIAO on the phone
hotspot and the PC on campus Wi-Fi with ProtonVPN. The firmware reported
`wifi=connected`, `tls=on`, `auth=yes`, `clock=ok`, and `ws=connected`. Button
presses sent 15–17 KB JPEGs; the app published `generating` then `ready`, and
the serial console printed `Request N accepted` then `Request N ready`. The
user confirmed one buzz on accept and two on ready.

Two fixes came out of the test:

- The app's 0.1 s status publisher could miss the transient `generating` state
  when the demo provider returned immediately, so the accepted buzz was
  skipped. `Application.generate` now publishes the current snapshot before
  starting the provider, and a `last_snapshot` guard prevents duplicate
  broadcasts.
- The original 110/120 ms motor pulses were not perceptible even though the
  motor worked with the USB dashboard's 750 ms test. The wireless pulses are
  now 350 ms, and the ready pattern is queued after the accepted pattern so a
  fast answer still produces one buzz then two. A `buzz` serial command was
  added for motor self-tests.

The stable `manu.wiphk.com` Worker path is implemented and unit-tested but was
not deployed or live-tested. The remaining limitations are listed in
`firmware/camera_wifi_client/README.md`.
