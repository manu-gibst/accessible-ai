# Stable Contabo connector

## Hosted app (from 2026-12-10)

The app now runs on the Contabo server as the systemd service `accessible-ai.service`, in OpenRouter-only mode (`--hosted`). The reverse-SSH connector described below is the rollback path.

Why: on 2026-12-10 phone photos stopped reaching the app. The PC reached Contabo through a congested VPN route, and every phone shared one reverse-SSH connection. A 3 to 5 MB photo held that connection for minutes, so keepalives and new handshakes waited behind it and phones showed "disconnected". Running the app on the server removes the PC, the VPN and the tunnel from the path. Phones also resize photos to at most 2048 px before sending.

```text
phone / XIAO -> wss://manu.wiphk.com/ws -> Cloudflare Worker
             -> https://manu-relay.wiphk.com/ws -> Contabo Nginx
             -> accessible-ai.service on 127.0.0.1:18765
```

Layout on the server:

- `/opt/accessible-ai`: code and the Python virtual environment.
- `/var/lib/accessible-ai`: all data (photos, chats, knowledge base, WhatsApp session), owner `accessible-ai`, mode 0700.
- `/etc/accessible-ai/env`: `ACCESSIBLE_AI_TOKEN` and `OPENROUTER_API_KEY`, owner root, mode 0600. Template: `env.example`. Never commit or copy the real file.

Ship the code and install (nothing is started or enabled by the install script):

```bash
git archive --format=tar HEAD | ssh contabo "sudo tar -x -C /opt/accessible-ai"
ssh contabo sudo bash /opt/accessible-ai/deploy/contabo/install.sh
```

Then fill in `/etc/accessible-ai/env` and run `systemctl enable --now accessible-ai accessible-ai-health.timer`. The timer runs `scripts/health_check.py` every minute; it restarts the service when it stops answering, at most 3 times in 15 minutes.

Link WhatsApp (shows a QR code to scan):

```bash
sudo -u accessible-ai env ACCESSIBLE_AI_WHATSAPP_AUTH=/var/lib/accessible-ai/whatsapp-auth PUPPETEER_CACHE_DIR=/opt/accessible-ai/.cache/puppeteer node /opt/accessible-ai/deploy/contabo/whatsapp/link.cjs
```

Logs:

```bash
journalctl -u accessible-ai
journalctl -u accessible-ai-health
```

Public check: with `ACCESSIBLE_AI_TOKEN` in your environment, `python scripts/check_public_ws.py` sends a 4 MB message through `wss://manu.wiphk.com/ws` and reports whether the app answered. It never prints the token.

Rollback: stop and disable the service and the timer (`systemctl disable --now accessible-ai accessible-ai-health.timer`), then run `scripts/host_contabo.py` on the PC as described below.

The install files use LF line endings (see `.gitattributes`) so they work on Linux.

## Camera capturing mode update (2026-11-03)

Worker version `d287220b-e770-40c6-8fa3-5550da2d2481` publishes the full-screen camera view, PC-backed photo gallery, Like/Remove actions, and per-photo AI results. The Windows backend was restarted with the gallery and stream protocol; the hosted page returned HTTP 200, the authenticated WebSocket reported an empty gallery, and a headless browser showed the capture view connected. The XIAO was flashed with low-resolution stream and high-resolution button-capture firmware. Its camera currently reports probe error `0x106 (ESP_ERR_NOT_SUPPORTED)` and Wi-Fi disconnected, so no physical stream was verified. An older USB camera diagnostic sketch also reported `camera_ready: false`; the new wireless firmware was restored afterward. No real model request was made for these checks.

The XIAO and browser use the stable `manu.wiphk.com` Worker hostname. The PC runs the Accessible AI app locally and opens an outbound SSH connection to Contabo; neither the PC nor its campus network needs an inbound port. The XIAO can use a 2.4 GHz phone hotspot while the PC stays on another network.

```text
XIAO / phone -> wss://manu.wiphk.com/ws -> Cloudflare Worker
                                      -> https://manu-relay.wiphk.com/ws
                                      -> Contabo Nginx 127.0.0.1:18765
                                      -> reverse SSH connection to PC 127.0.0.1:8765
```

The app validates the shared `ACCESSIBLE_AI_TOKEN` at `/ws`. The Worker serves the static phone page. The XIAO has been re-provisioned to `manu.wiphk.com`, port 443, TLS on, with its saved Wi-Fi credentials unchanged.

## Live state (2026-10-28)

Update on 2026-10-29: Worker version `1010f99e-d422-4bb5-a3e8-350eb89d13af` serves the Settings knowledge-base controls and **Submit photo** button. The PC app runs with `--no-desktop --manual-camera-submit`, so a wearable photo is staged in memory until the browser submits it. The public page returned HTTP 200 with both controls, and an authenticated WebSocket staged and discarded a synthetic photo without invoking AI. An unauthenticated WebSocket was rejected with HTTP 401. Unit, browser, Worker, and Wrangler dry-run checks passed. The previous automatic-generation behavior remains available if the manual flag is omitted, but the hosted page expects the flag.

Later on 2026-10-29: Worker version `7fb6a92b-f030-4745-83c1-785f07c63a06` added the dark page theme. The server began replacing a staged photo when it received another wearable image; the public WebSocket accepted two synthetic images and displayed the second, then the test photo was discarded. At that point, the older XIAO firmware still blocked a second physical capture while waiting for submission or discard.

Later still on 2026-10-29: Worker version `a0088455-0dbb-4b5d-8b71-d5dee6b0b1a2` removes the 20-file/8-MB knowledge upload cap. The page streams each document in 256-KiB chunks, and the server replaces the active knowledge base only after the full set succeeds. Browser testing uploaded 21 files totaling over 8 MB; the public WebSocket accepted the new protocol without changing the existing knowledge base. The XIAO firmware was then flashed on COM3 to permit another D1 capture while a photo is pending and to buzz briefly for every successful send. Its saved Wi-Fi and token survived the flash: camera, Wi-Fi, WebSocket, TLS, authentication, and clock all reported ready. Two live captures sent through the stable route; the second replaced the first, and the test photo was discarded. The user then confirmed that two physical button presses each gave a short buzz and the second photo replaced the first automatically.

Resolution update on 2026-10-29: The OV3660 firmware was flashed again for QXGA (2048 × 1536) capture at JPEG quality 10. The Windows app was restarted with normalization and previews capped at 2048 pixels per side; no Worker asset changed. With the phone hotspot on, a controlled live capture through the public route produced a 2048 × 1536 browser preview. The test photo was discarded without an AI request.

- Cloudflare has a DNS-only A record for `manu-relay.wiphk.com` pointing to the Contabo VPS. The existing `manu.wiphk.com` Worker domain was retained.
- A dedicated Nginx site and Let's Encrypt certificate serve the relay. Only `/ws` reaches the Windows app; all other HTTPS paths return 404. Nginx access logs are off, and its relay error log is restricted to critical events so WebSocket query tokens are not logged in routine errors. The certificate expires 2027-01-26. Certbot has a renewal timer and a deploy hook that reloads Nginx after a successful renewal.
- The Worker `accessible-ai-manu` was deployed with `DESKTOP_ORIGIN=https://manu-relay.wiphk.com` (version `56d01585-ed36-4800-86e5-74daadb245e9`). The prior Worker version was `6bb4fd04-ce12-4e96-90e3-7d8203998b7f` if rollback is needed.
- An authenticated WebSocket connected through the relay and Worker. A synthetic JPEG sent through the Worker reached the demo app and produced `generating` then `ready`. A WebSocket without the token was rejected with HTTP 401. The five Worker tests and Wrangler dry run passed.
- The XIAO on COM3 confirmed `camera=ready`, `wifi=connected`, `ws=connected`, `host=manu.wiphk.com`, `port=443`, `tls=on`, `auth=yes`, and `clock=ok` after the phone hotspot came on. A USB-console capture sent a 17 KB JPEG and logged accepted then ready. The first physical buzz pattern felt merged, so the firmware was updated to separate accepted and ready by at least 500 ms and flashed again. The user then confirmed one accepted buzz followed by two distinct ready buzzes from the external button.
- The demo app was stopped and the normal desktop app started through `scripts/host_contabo.py`. The public authenticated WebSocket returned its initial `idle` status, and the XIAO reported `ws=connected` after the switch. No real model request was made during this final check. The launcher is not a Windows service and will stop if its session exits. The public page remains online, but processing then becomes unavailable.

## Start and stop on the PC

From a PowerShell window in the repository root, after loading `ACCESSIBLE_AI_TOKEN` into the process environment, run:

```powershell
.\.venv\Scripts\python.exe scripts\host_contabo.py --no-desktop --manual-camera-submit
```

For a safe demo without model calls or desktop hooks, add `--demo --no-desktop`. Keep the terminal running; Ctrl+C stops the app and reverse SSH connector. The launcher never redeploys the Worker or changes DNS. The relay hostname remains stable across restarts. The PC and its SSH connection must still be running for the XIAO to receive answers.

## Preparation and checks

- `ssh contabo` reaches an Ubuntu 24.04 VPS. Nginx owns 80/443 and hosts other sites, so this uses a **new isolated hostname and site**. UFW already permits 80/443. Certbot is installed. SSH permits TCP forwarding, `GatewayPorts` is off, and port 18765 was free.
- A temporary `ssh -N -R 127.0.0.1:18765:127.0.0.1:8765 contabo` connection was tested with the local demo app. Contabo fetched `http://127.0.0.1:18765/` and received HTTP 200. Both test processes were stopped; the PC's 8765 listener and the VPS's 18765 listener were confirmed gone.
- [`scripts/host_contabo.py`](../../scripts/host_contabo.py) starts the desktop app and loopback-only reverse SSH connector, verifies that Contabo can fetch the app, and stops both processes on Ctrl+C. It was exercised with `--demo --no-desktop`, then stopped. It does **not** deploy or change the VPS.
- [`deploy/worker.mjs`](../worker.mjs) now strictly permits `https://manu-relay.wiphk.com` as the Worker origin in addition to the existing temporary `trycloudflare.com` form. It does not permit arbitrary origins. All five Worker tests pass.
- `manu-relay.http.conf` and `manu-relay.https.conf` are the deployed Nginx site templates. The HTTPS site proxies only WebSocket upgrades on `/ws`.

## Deployment record

The user explicitly asked to establish the connection. The following changes were applied on 2026-10-28:

1. Confirm `manu-relay.wiphk.com` is free in the Cloudflare zone and create a DNS-only A record for the Contabo IPv4 address. Keep the existing `manu.wiphk.com` Worker route.
2. Install only the new HTTP Nginx site from `manu-relay.http.conf`, create `/var/www/letsencrypt`, run `nginx -t`, then reload Nginx. Do not edit existing sites.
3. Obtain a public certificate with Certbot's webroot method for `manu-relay.wiphk.com`, using `/var/www/letsencrypt` as the webroot. Install the HTTPS template, run `nginx -t`, and reload. Verify the certificate and `https://manu-relay.wiphk.com/` with normal TLS validation.
4. Deploy the already-tested Worker with `DESKTOP_ORIGIN=https://manu-relay.wiphk.com` after checking the exact live Worker and domain ownership. This is a live change to `manu.wiphk.com` and must not be run as a routine test.
5. Started `scripts/host_contabo.py --demo --no-desktop` with `ACCESSIBLE_AI_TOKEN` loaded from the Windows user environment, tested the public Worker WebSocket, and provisioned the XIAO with `--host manu.wiphk.com --server-port 443 --secure --token --keep-wifi`.

The live XIAO press confirmed one accept buzz and two ready buzzes over the stable route. The demo was stopped and the normal launcher started. The hostname is stable, but the PC and reverse SSH connection must still be running for answers.

## Concurrent wearable capture update (2026-10-29)

The Windows app and XIAO firmware now allow another camera capture while the previous photo is being answered. A second capture replaces the pending photo shown on the page; it does not cancel the answer already being generated. The pending photo can be submitted when that answer is ready. The XIAO tracks the submitted request separately so its ready buzzes still belong to the earlier answer.

The app was restarted with `--no-desktop --manual-camera-submit`, the firmware was flashed to COM3, and Worker version `24ae7fc6-6518-4017-b7c6-2c7d0045d307` was deployed to `manu.wiphk.com`. The public page returned HTTP 200 with the updated capture instructions, and an authenticated public WebSocket reported `idle`. The project virtual environment passed 101 unit tests and 11 browser E2E tests. The user confirmed a physical second press showed a new pending photo while the first answer was generating. The public WebSocket subsequently reported `ready` for request 2.

## Formatted answer update (2026-10-29)

Worker version `f208a7ed-df42-473b-901e-c4213b4b3748` serves a bundled Markdown and KaTeX renderer. The public page, renderer script, CSS, and font returned HTTP 200. The Python backend now asks Codex for structured Markdown with math, sends that to the page as `formatted_response`, and keeps `response` as plain text for desktop typing. The user authorized the restart, so the previous in-memory answer and pending photo were cleared. The app restarted through `scripts/host_contabo.py --no-desktop --manual-camera-submit`; the public authenticated WebSocket reported `idle`, `pending_photo=false`, and the new `formatted_response` field. No real model request was made for this deployment check.

## Persistent PC launcher (2026-10-30)

The previously hidden `Start-Process` launcher exited after the tool session, leaving the public page online but its WebSocket disconnected. A Windows task named `AccessibleAIHost` now runs `scripts/start_host_contabo_task.ps1` at user logon. The task runs while the laptop is on battery or AC, and the script retries the app and SSH connector after an exit. It adds the stable Node and Codex CLI installation paths before starting the app, because Task Scheduler does not inherit the temporary shell's `fnm` PATH. The task reads `ACCESSIBLE_AI_TOKEN` from the Windows user environment; it stores no token in the task action or script.

At 2026-10-30 13:55 local time, the task was running, port 8765 was listening, the authenticated public WebSocket returned `idle`, and a headless browser showed `Connected` at `manu.wiphk.com`. The app still requires this PC to be on and the user logged in. To inspect it, run `Get-ScheduledTask -TaskName AccessibleAIHost` and read `.runtime/host_contabo.stdout.log` and `.runtime/host_contabo.stderr.log`.

Use a dedicated, restricted SSH forwarding account/key before treating this as long-term production. The current tested `contabo` alias logs in as root and should remain a prototype connector. Also verify that the public origin accepts only the expected traffic; the app's token remains the primary WebSocket authorization.

## Rollback

Stop `scripts/host_contabo.py` first. Restore the previous Worker origin/version if the new origin fails; the prior direct Quick Tunnel test remains a fallback. Remove the new Nginx site and DNS record only after confirming they are unused. Do not alter the VPS's existing Nginx sites or containers.

References: [Nginx WebSocket proxying](https://nginx.org/en/docs/http/websocket.html), [Cloudflare WebSockets](https://developers.cloudflare.com/network/websockets/), [OpenSSH client configuration](https://man.openbsd.org/ssh_config.5).
