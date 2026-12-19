# Accessible AI agent guide

## Purpose

This Windows application turns a deliberate screen capture or phone upload into an answer typed into a selected desktop textbox. The normal pipeline sends the image directly to Codex GPT-6 Sol, falling back to Claude Code (Opus 5.5, medium effort) if Codex fails for any reason other than a timeout. See `README.md` for setup and operation.

## Code map

- `accessible_ai/__main__.py`: CLI options, startup, desktop integration, and provider selection.
- `accessible_ai/pipeline.py`: model ID, Codex CLI subprocess, answer generation, and the Codex→Claude fallback.
- `accessible_ai/knowledge.py`: uploaded document extraction and local retrieval.
- `accessible_ai/providers.py`, `openai_api.py`: live provider choice (`auto`/`codex`/`claude`/`openrouter`, in memory, set by the `provider_set` WebSocket message) and the OpenRouter adapter (`openrouter` reads `OPENROUTER_API_KEY`, defaults to `qwen/qwen4-max`, and caps answers at 8,192 tokens; never log a key or image bytes). A pinned provider never falls back.
- `accessible_ai/claude.py`: Claude Code CLI adapter used as the fallback provider (read-only `Read` tool, temp directory).
- `accessible_ai/server.py`: image normalization, WebSocket/HTTP service, and generation job.
- `accessible_ai/state.py`: generation and typing state machine.
- `accessible_ai/desktop.py`, `typing_worker.py`, `clipboard.py`, `indicator.py`: Windows hooks, output pacing, paste, and progress dot.
- `web-ui/`: the ClearLens AI phone interface (Next.js + Tailwind, static export). `lib/backend.ts` is the only code that talks to `/ws`; `lib/chats.ts` turns gallery photos into chats. Run `npm ci && npm run build` inside `web-ui/` to rebuild; it copies the export into `accessible_ai/web/` (`index.html`, `_next/`). Commit the rebuilt output so the Python app runs without Node. Never edit those generated files by hand.
- `accessible_ai/page_check.py`, `page_detect.py`, `page_geometry.py`: page-framing check for staged photos (OpenCV). `server.py` sends its result as a `page_check` message after the preview; the classic page draws it as an overlay. Live preview frames (phone, and the browser camera via `page_probe`) are checked too: `page_live` messages carry the four corners, or `null`, and `web-ui/components/CameraPreviewView.tsx` draws the green outline (`PageOutline.tsx`). Advisory only; never blocks Snap or submission. Benchmark with `scripts/page_bench.py` on labeled photos kept in git-ignored `.runtime/quality-bench/`.
- `accessible_ai/web/classic.html`: the original single-file phone page, served at `/classic` as a fallback and covered by `tests/e2e_browser.py`. `phone-camera.html` is the second-phone camera page.
- Design parts the backend cannot do yet are marked `UNIMPLEMENTED(<feature-id>)` in code and show an "Unimplemented" badge. Find them with `grep -rn "UNIMPLEMENTED" web-ui`.
- `scripts/host_cloudflare.py`, `scripts/processes.py`, `deploy/`: optional public hosting and Worker proxy.
- `accessible_ai/logs.py`: timestamped log format and one-line handshake failures. `--hosted` offers OpenRouter only and skips the Codex/Claude CLIs; `--data-dir` keeps all data in one folder.
- `scripts/health_check.py`: probes the hosted app and restarts it with a restart budget. `scripts/check_public_ws.py`: sends a large message through the public WebSocket (needs `ACCESSIBLE_AI_TOKEN`; do not run it against the live URL as a routine test).
- `deploy/contabo/`: systemd service and timer files, `env.example`, `install.sh`, `whatsapp/` (the server's own WhatsApp package and QR link script). Keep these files LF (`.gitattributes`).
- `tests/`: unit, browser, proxy, hosted, and native Windows tests.

## Camera

The phone is the only camera. A camera phone (`accessible_ai/web/phone-camera.html`) connects to `/ws`, sends `{"type":"camera_register","source":"phone"}`, then streams preview frames and sends photos. Any non-viewer connection must register first or the server answers "Register as the phone camera first." A registered phone's `image` message is always staged in memory for the browser's **Submit photo** button; only submission starts AI generation. `capture_photo` adds a photo to the gallery.

## Accounts

Hosted mode keeps people and phones in `accounts.db` (`accounts.py`, secrets stored only as hashes) and each person's photos and knowledge base under `users/<id>/` (the owner is `users/owner/`; `migrate.py` moves the old single-user layout once). A `Workspace` holds one person's state. The owner signs in to `/admin` with Google (`google_auth.py`): the admin page sends the Google ID token once as `/ws?admin=1&google=…`; only a valid token for `ACCESSIBLE_AI_GOOGLE_CLIENT_ID` whose verified email is `ACCESSIBLE_AI_OWNER_EMAIL` (server environment only; the repository is public) gets a 30-day `__Host-aai-admin` session cookie, and `?admin=1&config=1` returns only the public client ID. The master token still opens admin. Each person has a personal link, `/?key=<invite code>`: it is a bearer link, so anyone who has it opens that person's app on any browser with no sign-in and no device record; the app sends `key` only on its `preview=1` sockets. Its current value is kept readable in the `links` table so admin can show **Copy link** at any time (device secrets, pairing codes and admin sessions stay hashed). It never expires, and making a new link, revoking or deleting the person stops it and closes open sockets that used it. Older `/join/<code>` links redirect to it; camera phones still pair once with `/pair/<code>` and a device cookie. Identity comes only from the handshake (personal link, cookie or master token checked in `Application.identify`); never add a message that takes a user id, and never read one from a client message. PC mode has no accounts (`app.accounts is None`). `--hosted` requires `--public-url` and refuses `--photo-dir` and `--knowledge-file`.

## Development workflow

1. Make focused changes with tests near the relevant module. Preserve the state machine and keyboard-hook safety behavior.
2. Start with `python -m unittest tests.test_pipeline -v` for model-flow changes, then run `python -m unittest discover -s tests -v`.
3. Run `npx tsc --noEmit` in `web-ui/` for UI changes, and `python tests/e2e_browser.py` for phone-page or WebSocket changes (it tests `/classic`), and `node --test deploy/worker.test.mjs` for Worker changes. Browser E2E uses `--demo` and spends no model usage. Run `python tests/e2e_browser.py` also after page-check overlay changes.
4. Requests to the normal app and `tests/e2e_hosted.py` make real model requests. Avoid them for routine tests; disclose when live-provider verification is needed.
5. Do not start desktop-hook or native typing tests against the user's real applications. The native tests open disposable windows and can take focus.

## Safety and operations

- Images and candidate answers contain user data. Do not log their bytes or text, persist them, or put them in test fixtures from real users. Temporary files must be removed after each request.
- Never print, commit, or copy API tokens or CLI authentication files. Provider subprocesses (Codex and the Claude fallback) should remain confined to temporary directories; Codex stays read-only and Claude only gets the `Read` tool.
- Local mode has no login or pairing: anyone who can reach the endpoint can submit an image and see the current answer. Hosted mode requires the shared `ACCESSIBLE_AI_TOKEN`; the page URL needs `?token=…`. The static page itself is public. Do not describe local mode as authenticated or private.
- Do not run `scripts/host_cloudflare.py` as a test: it can redeploy the live Worker at `manu.wiphk.com`. Use isolated demo/browser/Worker tests instead. Do not deploy or change DNS without explicit user direction.
- The hosted app stores photos, chats, the knowledge base and the WhatsApp session on the Contabo server under `/var/lib/accessible-ai`. Never copy `/etc/accessible-ai/env`. Do not restart or redeploy the server service without the user's direction.
- Hosting depends on a locally running Windows app and connector; the static page being online does not mean the backend is available.
- Do not commit `.runtime/`, virtual environments, `node_modules/`, generated caches, credentials, or legacy handoff notes.
