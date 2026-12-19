# Host the app on Contabo — design

Date: 2026-12-10. Status: approved in conversation; awaiting spec review.

## Why

On 2026-12-10 the phone-camera setup stopped working through `manu.wiphk.com`. Snapping a photo (or uploading one from the viewing phone) made the phone show "disconnected" after about 30 seconds, and uploads failed with "Could not reach the PC to upload the photo." The photo never reached the PC.

Measured cause:

- The PC reaches Contabo through ProtonVPN. The route between the VPN exit and Contabo was congested: Contabo-to-PC transfers swung between about 1 MB/s and 21 KB/s, with round trips from 71 to 307 ms. Over the same VPN at the same time, Cloudflare downloads ran at a steady 4.7 to 5.4 MB/s, and Contabo's uploads to Cloudflare ran at 12 to 28 MB/s. Only the PC–Contabo route was bad.
- Every phone connection shares one reverse-SSH TCP connection. After 36 hours on that route its congestion window had collapsed to 2 packets (about 18 KB/s toward the PC), with 5.4% of its data retransmitted.
- A snapped photo is one 3 to 5 MB WebSocket message. At that speed it holds the tunnel for minutes, and everything behind it waits: keepalive pings, status messages and new handshakes. The server's keepalive closes the phone's socket after about 30 seconds, and the Worker gives up on new handshakes after 5 seconds.
- The server itself was not at fault: a demo copy processed a 3.6 MB photo in 0.7 s without stalling other clients.

The PC is no longer needed for answers: OpenRouter is an HTTP API, desktop typing is already off in the hosted setup (`--no-desktop`), and Codex and Claude Code are being dropped from the hosted app. Moving the app onto Contabo removes the PC, the VPN and the tunnel from the path.

## Goals

- The hosted app runs on Contabo without the PC, at the same public addresses.
- Photos are sent at the size the server keeps, so a weak phone connection carries less data.
- Every connection opening and closing is logged with a timestamp, so the next failure can be diagnosed from evidence.
- The service restarts itself when it stops answering.
- The existing gallery, chats, knowledge base and WhatsApp recipients move over.

## Non-goals

- Codex and Claude Code on the server. The hosted app is OpenRouter-only.
- Desktop typing, screen capture and the corner hooks on the server. The PC code stays in the repo for local use.
- Changes to the Cloudflare Worker's code or settings, DNS, TLS or the XIAO firmware. (The Worker is redeployed once, unchanged, to publish the rebuilt pages.)
- Docker, a separate upload channel, or cloud-only (Worker) hosting.

## Architecture

```
Phone / XIAO
  -> https://manu.wiphk.com           (Cloudflare Worker, unchanged)
  -> https://manu-relay.wiphk.com     (Contabo Nginx site, unchanged)
  -> 127.0.0.1:18765                  (now the app itself, not the SSH tunnel)
  -> accessible-ai.service            (systemd, user accessible-ai)
```

- Code: `/opt/accessible-ai`, a checkout of this repository, with its own virtual environment at `/opt/accessible-ai/.venv`.
- Data: `/var/lib/accessible-ai`, owned by the `accessible-ai` user, mode 0700.
- Secrets: `/etc/accessible-ai/env` (root-owned, mode 0600, read by systemd): `ACCESSIBLE_AI_TOKEN`, `OPENROUTER_API_KEY`, and optionally `OPENROUTER_MODEL`. Never committed and never printed.
- The app binds to `127.0.0.1` only. Nginx's existing `location = /ws` and `/share/...` blocks already proxy to port 18765, so no Nginx change is needed. Nothing new is reachable from the internet.
- `scripts/host_contabo.py` and the reverse-SSH connector remain in the repo as the rollback path and for local development; they are not part of the hosted setup.

## App changes

### 1. Hosted mode (`--hosted`)

A new command-line flag for running without the PC:

- The provider selector offers only `openrouter` and selects it by default. `auto`, `codex` and `claude` are not listed. Startup fails with a clear message if `OPENROUTER_API_KEY` is missing.
- Startup does not call `find_codex()` or `find_claude()`, and no `ClaudeChat` is created. Gallery chats, including multi-photo chats, use the OpenRouter client, as they already do when OpenRouter is selected.
- `--hosted` implies `--no-desktop`, and it refuses `--host` values other than loopback addresses.
- `--manual-camera-submit` and `--public-url` keep their current meaning. The service passes `--hosted --manual-camera-submit --public-url https://manu.wiphk.com --port 18765`.
- Without `--hosted`, behaviour is unchanged.

`ProviderSelector` takes the list of offered choices and the default, instead of the fixed `CHOICES` and `"auto"`. The Settings picker already renders whatever `provider_config` lists, so it shows only OpenRouter with no UI change.

### 2. One data directory (`--data-dir`)

Today the photos, chats, `knowledge.json` and `whatsapp-recipients.json` default to `.runtime/` inside the code folder. A new `--data-dir PATH` sets one root for all of them:

| Data | Path under the data directory |
|---|---|
| Gallery photos and `index.json` | `photos/` |
| Chat sessions | `photos/chats/` (unchanged relative to photos) |
| Knowledge base | `knowledge.json` |
| WhatsApp recipients | `whatsapp-recipients.json` |
| WhatsApp login session | `whatsapp-auth/` |

The existing per-item flags (`--photo-dir`, `--knowledge-file`) still win when given. Without `--data-dir` the default stays `.runtime/`, so the PC setup is unchanged.

The WhatsApp helper currently keeps its login in `~/.config/hall17-whatsapp`. Its data path becomes configurable through an environment variable that the app sets to `<data-dir>/whatsapp-auth`, and the helper keeps its current default when the variable is absent.

### 3. Resize photos on the phone

The server keeps at most 2048 pixels on the long side (`normalize_image`), so larger photos are wasted bytes.

- `accessible_ai/web/phone-camera.html`: the full-resolution capture is drawn to a canvas no larger than 2048 px on its long side and encoded as JPEG at quality 0.9 before sending. The 10 MB check stays as a final guard.
- `web-ui`: one shared helper in `web-ui/lib/` resizes before base64 encoding. It is used for gallery uploads from the viewing phone (`uploadToGallery` in `backend.ts`) and for the browser's own camera capture (`CameraPreviewView.tsx`).
- `accessible_ai/web/classic.html` currently sends the chosen file unchanged; it gets the same resize before sending.
- EXIF orientation is applied before resizing, so the picture is not rotated after the EXIF data is dropped (browsers apply it when decoding with `createImageBitmap(..., {imageOrientation: 'from-image'})`).
- The server keeps its own limits and normalization; it does not trust the client to have resized.

Expected effect: a 3 to 5 MB phone photo becomes about 0.5 to 1 MB.

The public pages on `manu.wiphk.com` are static assets of the Cloudflare Worker (`deploy/wrangler.jsonc`, `assets.directory = ../accessible_ai/web`), not files served by the app. The resize reaches the phones only after the Worker is redeployed with the rebuilt pages. That deploy keeps `DESKTOP_ORIGIN=https://manu-relay.wiphk.com` and changes nothing else.

### 4. Timestamped connection logs

- Logging uses a format with ISO timestamps (`%(asctime)s %(levelname)s %(name)s: %(message)s`), set up once at startup.
- On every WebSocket open: the role (`viewer` or `camera`; a camera that registers as the phone camera is logged again as `phone`) and a short random connection id. Client addresses are not logged: behind the Worker and Nginx they are all the same loopback address.
- On every close: the same id and role, how long it was open, the close code, and whether the server or the client closed it. The two existing places where the server closes a client (`send_status` timeouts, and errors) also log their reason.
- Failed handshakes log one line instead of a full traceback.
- Never logged: image bytes, answer text, prompts, tokens, WhatsApp numbers.

Under systemd this goes to journald: `journalctl -u accessible-ai --since "10 min ago"`.

## Operations

### systemd service

`deploy/contabo/accessible-ai.service`, installed to `/etc/systemd/system/`:

- `User=accessible-ai`, `WorkingDirectory=/opt/accessible-ai`, `EnvironmentFile=/etc/accessible-ai/env`.
- `ExecStart=/opt/accessible-ai/.venv/bin/python -m accessible_ai --hosted --data-dir /var/lib/accessible-ai --manual-camera-submit --public-url https://manu.wiphk.com --host 127.0.0.1 --port 18765`.
- `Restart=always`, `RestartSec=3`.
- Hardening that does not break the app: `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectSystem=strict` with `ReadWritePaths=/var/lib/accessible-ai`, `ProtectHome=yes`. Because home directories are hidden, `HOME=/var/lib/accessible-ai` and `PUPPETEER_CACHE_DIR=/opt/accessible-ai/.cache/puppeteer` are set in the unit, so the WhatsApp helper's Chromium and its caches never touch a home directory.

### Health check

`scripts/health_check.py` and `deploy/contabo/accessible-ai-health.{service,timer}`:

- Every minute, it opens an authenticated WebSocket to `ws://127.0.0.1:18765/ws?preview=1` and waits up to 10 seconds for the first `status` message.
- On failure, it logs the reason and runs `systemctl restart accessible-ai`. The health unit runs as root so it can restart the service; it only reads the token from the env file and opens one local connection.
- After three failed restarts within 15 minutes it stops restarting and logs an error, so a broken deploy does not loop forever.

### WhatsApp on the server

- Install the WhatsApp helper (the `wa.js` script and its `whatsapp-web.js` dependency) under `/opt/accessible-ai`, plus the Chromium libraries Puppeteer needs.
- `ACCESSIBLE_AI_WHATSAPP_SKILL` in the env file points to the installed script.
- One-time link: run the helper's link command over SSH, show the QR in the terminal, and Nurassyl scans it from WhatsApp → Linked devices. The PC's session is left alone and can be removed later from the phone.
- The saved recipients file is copied with the rest of the data.

## Migration and cutover

1. Install on Contabo: create the user and directories, check out the code, create the virtual environment, install dependencies (including OpenCV), and write the env file.
2. Dry run: start the app with `--demo` on a spare loopback port and check the page, an authenticated WebSocket and a photo capture over SSH port forwarding. No model calls.
3. Copy the data from the PC: `.runtime/photos/` (about 38 MB, including chats), `.runtime/knowledge.json`, `.runtime/whatsapp-recipients.json`. Files keep their names; the photo index is copied as is.
4. Link WhatsApp (needs Nurassyl).
5. Cutover (needs Nurassyl's go-ahead): stop the PC host (`host_contabo.py`, which frees remote port 18765), then start `accessible-ai.service` and the health timer.
6. Verify through the public URL: the page loads, an authenticated WebSocket connects, a 4 MB message reaches the server and gets its reply, a real phone snap appears in the gallery, and one OpenRouter answer completes. The journal shows the open and close lines.

Rollback: stop `accessible-ai.service` and its timer, then run `scripts/host_contabo.py` on the PC again. DNS, TLS, Nginx and the Worker are unchanged, so nothing else needs undoing. Photos taken on the server after cutover would need copying back to the PC.

## Error handling

- `OPENROUTER_API_KEY` missing in hosted mode: the app exits at startup with a clear message; systemd's journal shows it.
- OpenRouter errors and timeouts: unchanged. The photo returns to Pending with the existing safe error text.
- WhatsApp not linked or failing: unchanged. Delivery failures are reported, and answers still complete.
- App hung: the health check restarts it within about a minute.
- Server restart: systemd starts the service at boot (`WantedBy=multi-user.target`).

## Testing

- Unit: hosted startup offers only OpenRouter and does not look for Codex or Claude; startup fails without the key; `--hosted` refuses a non-loopback host; `--data-dir` places each file where the table says, and per-item flags still override it; the connection log lines contain the expected fields and never the payload.
- Unit (`web-ui`): the resize helper caps the long side at 2048 px and leaves smaller images as they are.
- Existing: `python -m unittest discover -s tests -v`, `npx tsc --noEmit` in `web-ui/`, `python tests/e2e_browser.py`, `node --test deploy/worker.test.mjs`.
- Health check: unit-tested against a fake server that answers, one that never answers, and one that refuses the connection.
- Live, after cutover: the public checks listed in the cutover steps. The 4 MB message check is the one that failed on 2026-12-10.

## Security notes

- The hosted app keeps its token check. The static page stays public, as today.
- The service runs as an unprivileged user with write access only to its data directory.
- Photos, chats and answers are now stored on Contabo, not the PC. The README and `AGENTS.md` are updated to say so.
- The OpenRouter key and the access token live only in the root-only env file on the server.
