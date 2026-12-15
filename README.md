# Accessible AI

A Windows app that turns a screenshot or phone photo into a reviewed AI response, then types it into your selected textbox at your pace.

For contributors and coding agents, see [AGENTS.md](AGENTS.md). The app is local-first; the optional public phone page requires a shared access token when hosted.

## Setup (PowerShell)

Requires Windows 10/11, Python 3.11+, and an installed, authenticated Codex CLI. It uses your Codex CLI login and model access; it does not require a separate API integration. Requests count toward your Codex account. If Codex fails for any reason other than a timeout (for example, out of tokens), the request is retried once with Claude Code (`claude-opus-5-5`, medium effort), which needs an installed, signed-in `claude` CLI and counts toward your Claude plan. If Codex fails (for example, out of tokens), the app retries once with Claude Code (`claude-opus-5-5`, medium effort) using your `claude` login; Codex timeouts do not fall back.

For a quick start, run `codex login` once, then start the server from this folder with `./run.cmd` (or `.\run.cmd` in PowerShell). The launcher creates `.venv` and installs the app on first use. Pass options through it, for example `.\run.cmd --demo --no-desktop`.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
codex login
.\.venv\Scripts\python -m accessible_ai
```

Run from a normal terminal on your Windows desktop. The app prints its URLs. Use `127.0.0.1` on the computer; open the URL with your computer's LAN IP on your phone, on the same Wi-Fi. If Windows Firewall prompts, allow the app on your private network. Guest Wi-Fi isolation or a VPN can prevent phone access. In local mode there is no pairing or login: anyone who can reach the site can submit images and view responses while the desktop app is connected. When hosting, set `ACCESSIBLE_AI_TOKEN`; `/ws` rejects connections without it, and the page URL needs `?token=…`.

## Using it

### Wearable camera capturing mode

Open **Settings** on the phone page and turn on **Camera capturing mode**. The choice is saved in that browser on that device. The page fills the screen with a low-resolution live view from the connected XIAO. Press the XIAO button to capture a 2048 × 1536 photo. The **1 photo / 2 photos** button opens the gallery. Each photo starts **Pending**; tap **Like** to ask AI, watch **Processing** then **Done**, and open the photo to read its answer below the image. Closing the photo after the answer is available marks it **Finished**. **Remove** deletes its image, thumbnail, and answer from this PC. The gallery is shared by devices with the hosted access token and survives app restarts in `.runtime/photos/`.

Turn the switch off to use the existing staged-photo flow. The camera streams only while at least one app page has capturing mode open; it sends about two 320 × 240 JPEG frames per second. The live stream is not recorded.

To use another phone instead of the XIAO, open **Settings → Camera source → Another phone's camera** on the viewing phone. Tap **Copy camera link** and open that link on the camera phone. Allow camera permission and keep its page open. The viewing phone shows a live preview up to 240 × 180 at about five frames per second, preserving the camera's aspect ratio. Slow connections skip preview frames rather than queue them. Tap **Capture photo** on either phone to save a high-resolution photo to the same gallery. The camera phone needs a secure HTTPS page (such as `manu.wiphk.com`); a LAN HTTP URL on a second phone cannot use browser camera access. Anyone with the hosted token link can access the camera page and gallery, so share that link only with your devices. Photos are still normalized to a maximum side of 2048 pixels on the PC.

The camera phone page asks for a screen wake lock while visible. Tap **Dim screen & lock touch** to cover the display with black, request fullscreen, and prevent accidental taps inside the page; press and hold **Hold 2 seconds to unlock** to get the controls back. Android system navigation can still leave fullscreen. To limit accidental Home/Recents navigation, enable Android **App pinning** (also called **Screen pinning**) in phone settings and pin the browser while the camera page is open. Pinning keeps the browser app in view but does not disable its own Back navigation. The phone screen remains on and the camera continues to send frames. The browser cannot disable the phone's touchscreen at the operating-system level or guarantee camera access after the power button turns the screen off. If wake lock is unavailable, use the phone's screen-timeout setting and keep the camera page in the foreground.

For a USB signal and camera debug page on this PC, run `.\debug-camera.cmd` and open `http://127.0.0.1:8766/`. It reads D1, D3, and D0 signals over COM3 and shows a live preview from the local app server. It also has a camera-probe retry button. No model call is made by opening the page.

1. **Screenshot:** hold the pointer within six pixels of the primary screen's **top-right corner** for 0.45 seconds. It captures that screen once and sends the image to the AI pipeline. Leave the corner before triggering again.
2. **Phone:** open the website URL. Choose **Take a photo** or **Choose a picture**, optionally add instructions, and tap **Get answer**. Images and response updates travel through a WebSocket. The camera button uses the phone browser's file/camera picker and works without a live camera stream. Choose JPEG/PNG/WebP if your phone defaults to HEIC.
3. A 7-pixel `#b70000` dot appears near the top-right of the laptop screen while the answer is generated and reviewed. It disappears when generation ends and hides during screenshots.
4. Wait until the page shows the answer is ready. Click your destination textbox on the computer, then hold the pointer in the **bottom-left corner** for 0.45 seconds. Hovering preserves keyboard focus.
   The page displays answers with headings, steps, lists, and typeset math when the model supplies Markdown. Desktop typing and Ctrl+V use a plain-text version without Markdown markers; complex LaTeX may still appear as readable source notation.
5. Each fresh press of a letter, number, punctuation, Space, Backspace, Tab, or Enter queues the next response character instead of that physical key. Holding a key doesn't advance repeatedly. Shift alone doesn't advance. Unicode characters are supported. You can press quickly; queued characters are sent to the destination at a steady pace. **Ctrl+V pastes the entire remaining answer immediately**, replacing your clipboard contents with that text.
6. **Escape pauses** and suppresses that Escape press. A navigation/function key or Ctrl/Alt/Windows shortcut other than Ctrl+V pauses and passes through normally. Revisit the bottom-left corner to resume. Changing the foreground window also pauses on the next typing key. After the final character, extra typing keys are ignored while the pointer remains in the bottom-left corner; move it away to resume normal typing. If it was already away, the pointer moves to the screen center as before.
7. Press **Ctrl+C in the app's terminal** to stop it.

Only one response is active. New requests are rejected during generation or typing. Submitting another image while ready or paused replaces the previous answer. The first version checks the foreground window, so selecting a different textbox within the same window does not pause it. Newlines are sent as Enter and tabs as Tab: destination apps may submit a form or change focus. Prefer a multiline text editor for responses with these characters. Windows blocks input into some elevated or protected apps.

The answer renderer is bundled locally with the page. After changing `deploy/answer-renderer.js` or its dependencies, run `npm install` and `npm run build:renderer` in `deploy/` before serving or deploying the page. The generated files live under `accessible_ai/web/vendor/`.

## ClearLens interface

The app page at `/` is the ClearLens AI interface (`web-ui/`): a camera screen with live preview and a thumb-zone row, All AI Chats, and Settings. Everything on it is connected to the PC app:

- **Camera** shows the live stream of the source chosen in Settings (wearable, another phone, or this device's camera). **Snap** captures from the phone or device camera; the wearable uses its own button. **Load Image** adds pictures from this device. Pictures wait on the PC as the collected count; tap the thumbnail to send them to AI, one photo per chat. **Clear** discards them.
- **All AI Chats** are the PC's gallery photos that were sent to AI. Opening one shows the photo and its answer; **Delete** removes it from the PC.
- **Settings** manages the camera source (with the other-phone link), WhatsApp recipients, and the knowledge base (an upload replaces it).

**AI provider.** Settings has an **AI Provider** picker: *Automatic* (Codex, then Claude Code if Codex fails), *Codex*, *Claude Code*, or *OpenRouter* (shown with the model it uses, Qwen 4 Max by default). A specific choice is used alone: if it fails you see the error and nothing falls back. The choice applies to the next request and resets to Automatic when the app restarts. OpenRouter needs the `OPENROUTER_API_KEY` environment variable on the PC (never stored or logged by the app). The default model is `qwen/qwen4-max`; change it with `--openrouter-model` or `OPENROUTER_MODEL` (any OpenRouter model that accepts images works). `openai/gpt-6.1-sol` was tried first but OpenRouter refused it for this account with HTTP 403. Choosing it **sends your photos to OpenRouter and on to the model's maker**. Photos in one chat work with Claude Code or OpenRouter, not Codex alone.

While the camera screen is open, the PC checks the live preview for a paper page. When it sees a page with all four corners inside the frame, the screen shows a green outline on the page and a **Page detected** chip; when it does not, nothing is shown. This never blocks **Snap** and works for the wearable, another phone, and this device's camera (PC mode only; the cloud fallback has no check).

Some parts of the design have no backend yet and appear disabled with an "Unimplemented" badge: text-only chats and follow-up questions. Several photos sent together become one chat with one answer: each ClearLens chat is a Claude Code session (`--session-id`) in its own folder under the photo directory (`chats/<id>/`), and the chat's pictures live there. Its share link and WhatsApp message show only the first photo (`UNIMPLEMENTED(multi-image-share)` in `server.py`). Chat sessions are also kept by Claude Code under `~/.claude/projects`; deleting a chat removes its folder but not that transcript. The knowledge base is replace-all or clear-all by design. List them with `grep -rn "UNIMPLEMENTED" web-ui`. The previous page remains at `/classic`.

To change the interface, edit `web-ui/` and run `npm ci && npm run build` there. The built files are committed under `accessible_ai/web/`, so running the app needs no Node.

### Page check on staged photos (classic page)

When a camera photo is staged, the app checks whether the A4 page is well enough in frame and shows **Photo OK** or **Retake photo** under the preview, with the detected page outline, corners and text area drawn on the photo (dashed corners are outside the frame: placed where the page edges seen in the photo meet, or from the A4 shape). The check is advisory: **Submit photo** always works. It uses OpenCV and runs on this PC. To compare it with your own labeled photos, put them in `.runtime/quality-bench/good/` and `bad/` and run `.\.venv\Scripts\python scripts\page_bench.py .runtime\quality-bench --overlay`.

## Options

```powershell
# Select a Codex model and a longer corner dwell
.\.venv\Scripts\python -m accessible_ai --model gpt-6.1-sol --dwell 0.7

# Custom default instructions, used for screenshots and phone uploads without instructions
.\.venv\Scripts\python -m accessible_ai --prompt "Read the image and answer briefly in English."
.\.venv\Scripts\python -m accessible_ai --prompt-file instructions.txt

# Try the phone flow without calling Codex or installing keyboard hooks
.\.venv\Scripts\python -m accessible_ai --demo --no-desktop

# Restrict access to this computer
.\.venv\Scripts\python -m accessible_ai --host 127.0.0.1

# Optional HTTPS/WSS with a certificate trusted by your phone
.\.venv\Scripts\python -m accessible_ai --cert certificate.pem --key private-key.pem
```

Default port: `8765`. Each AI stage has a `180`-second timeout (`--timeout`); an image can take up to three stages. The phone interface can also run without desktop control on other operating systems with `--no-desktop`. Model access depends on your CLI accounts; override an unavailable model with the corresponding option.

HTTP/WS is intended for a trusted local network. For encrypted traffic, provide a trusted certificate with `--cert` and `--key`. No public hosting or relay is required. Live camera APIs are deliberately unnecessary; the capture file picker works on mobile browsers over local HTTP, subject to device/browser support.

## How it works

`desktop.py` installs a Windows low-level keyboard hook and monitors screen corners. It suppresses physical typing keys only while armed, ignores injected events, and queues response characters for a separate worker to send through Windows `SendInput` at a steady pace. It doesn't record physical key text. `indicator.py` displays a small, non-activating red dot during generation. `state.py` manages generation, ready, typing, pause, and completion states.

`server.py` serves the phone page and an optionally token-protected WebSocket on the same port. Images are limited to 10 MB and 25 megapixels, rotated according to EXIF, stripped of metadata, and resized to at most 2048 pixels on either side before submission. Images are never captured automatically outside the corner trigger or explicit phone upload.

`pipeline.py` sends the image and instructions directly to Codex GPT-6 Sol by default. Codex runs in read-only mode in its own temporary directory with an ephemeral session; temporary images are removed afterward. Requests use your existing Codex CLI authentication. Codex's operational logs and retention policies may still apply. See [Codex non-interactive use](https://developers.openai.com/codex/non-interactive/).

## Checks

```powershell
.\.venv\Scripts\python -m pip install -e ".[test]"
.\.venv\Scripts\python -m unittest discover -s tests -v
.\.venv\Scripts\python tests/e2e_browser.py
```

Tests cover corner dwell, typing state and resumption, focus changes, physical key suppression, held-key repeats, injected keys, final pointer movement, HTTP serving, direct WebSocket upload/status, malformed images, pipeline verdict/fallback, and CLI errors/timeouts. They use mocked keyboard output and model responses, so they do not install hooks or spend provider usage. Actual OS input and phone camera behavior need a manual desktop/phone check.

The optional Windows tests `python -m tests.e2e_indicator` and `python tests/e2e_native_typing.py` briefly open test-only desktop windows. The native typing test can temporarily take keyboard focus, then closes its window and restores the previous focus. These windows never appear during normal app use.

The browser E2E script starts and stops its own demo server and headless browser. It checks both image inputs, repeat uploads, direct connection, reconnect/reload, validation, and mobile layouts. It tries installed Edge, then Chrome, then Playwright Chromium. If none is available, install one with `.\.venv\Scripts\python -m playwright install chromium`. This test uses a fixed demo answer rather than live providers.

## Hosting at manu.wiphk.com

The phone page is deployed as the Cloudflare Worker `accessible-ai-manu`. The `/ws` Worker route normally forwards to the desktop connector. When the PC is offline and cloud fallback is configured, it uses the OpenAI API (`gpt-5.4`) for image answers. Cloud camera photos and answers exist only in the active cloud session's memory and are discarded when it ends or the service restarts. They are not saved to Cloudflare storage or synchronized with PC photos. Desktop typing and uploaded knowledge documents need the PC. Hosting requires `ACCESSIBLE_AI_TOKEN` (16–128 URL-safe characters); `/ws` rejects connections without it, and the hosted page URL needs `?token=…`.

To enable cloud fallback, first rotate any API key that was shared in chat. From this repository, run `setup-cloud-fallback.cmd`. It prompts for the new OpenAI API key and the existing `ACCESSIBLE_AI_TOKEN`, then deploys the Worker. Both values are entered as Cloudflare secrets; they are not saved in source. Keep the `?token=…` URL private. When a phone switches to cloud, it stays there until you tap **Use PC again** in Settings. Open the updated camera link on the other phone so both phones use the same backend. OpenAI API usage is billed to the configured account.

WhatsApp answer delivery uses the linked WhatsApp Web session from `C:\Users\nuras\hall17\.claude\skills\whatsapp`. In Settings on the hosted PC connection, enter up to five `+`-prefixed international numbers, one per line, and save. The PC stores only the numbers in `.runtime/whatsapp-recipients.json`; an empty list disables delivery. When AI finishes a gallery photo, each saved recipient receives that photo with a private link as its caption. The linked page displays the stored gallery photo and answer without another model request; it works only while the PC host is online. Removing the gallery photo revokes its link. Ordinary uploads and cloud-only answers do not send WhatsApp messages. The image and link are passed to the sender through standard input, not command-line arguments or app logs. Delivery runs in the background and reports sent or failed in Settings.

The stable connection uses a dedicated HTTPS relay on Contabo. The PC opens an outbound reverse SSH connector to the relay, so the PC and XIAO can use different networks. The Worker now forwards `/ws` to `https://manu-relay.wiphk.com`; its public hostname remains `manu.wiphk.com` across PC restarts. The PC and connector must still be running for image processing. See [the deployment record](deploy/contabo/README.md).

On this PC, run `.\manu.cmd` from the repository root. It uses the token saved in your Windows user environment, starts the `AccessibleAIHost` scheduled task, and checks the public WebSocket. The task keeps the app and connector running after the command returns. Use `.\run.cmd` only for the local server.

To run the stable connector manually instead, load `ACCESSIBLE_AI_TOKEN` into the process environment and run:

```powershell
.\.venv\Scripts\python.exe scripts\host_contabo.py --no-desktop --manual-camera-submit
```

For a demo without model calls or desktop hooks, add `--demo --no-desktop`. Keep the terminal open; Ctrl+C stops the local app and SSH connector. The Contabo launcher does not redeploy the Worker or change DNS.

For live XIAO button, LED, motor, Wi-Fi, and WebSocket signals on this PC, run `.\.venv\Scripts\python.exe scripts\camera_wifi_dashboard.py --port COM3` and open `http://127.0.0.1:8766/`. Its LED and motor test buttons do not send photos or call the model. The page reports GPIO commands, not measured current through the breadboard. See [wireless camera diagnostics](firmware/camera_wifi_client/README.md#local-signal-monitor).

For a removable cardboard cover around the current USB-powered breadboard and attached camera, use the [temporary USB enclosure guide](docs/temporary-usb-enclosure.md). It keeps the LiPo disconnected and places the power bank in a pocket.

For the smaller sewn version **without the breadboard**, use the [soldered USB wearable guide](docs/soldered-usb-wearable.md). It lists every wire, the assembly order, and the checks before moving from PC USB to a power bank.

### Knowledge base for camera answers

Open the app page with your normal access token, select **Settings**, and upload documents or a folder. Supported formats are TXT, Markdown, PDF, and DOCX. The page sends documents in small pieces, with no fixed file-count or combined-upload-size cap; larger sets take longer to extract and use more PC memory and disk space. Uploading replaces the current knowledge base only after all files succeed; **Clear knowledge base** deletes it. The app stores extracted text only in `.runtime/knowledge.json` on this PC, so it remains available after restarting the app. The file is ignored by Git. Anyone with the hosted access token can replace or clear this shared knowledge base.

When the extracted text is small, the model receives all of it with the image. For larger collections, the model first reads the image to form a search query; the app selects matching excerpts and sends those with the image for the final answer. Larger collections therefore use two model calls and can take longer. Scanned PDFs without selectable text need OCR before upload. Hosted uploads pass through Cloudflare and Contabo to this PC; this app does not configure storage on either relay.

#### Lecture slides

A PDF whose pages are mostly landscape is treated as a lecture slide deck. Export PowerPoint files to PDF first; `.pptx` is not read. At upload the app renders each page (with `pypdfium2`, or PyMuPDF if that is all that is installed), drops blank pages and all but the last step of animation builds, and sends the slides six at a time to OpenRouter's vision model (`OPENROUTER_API_KEY` must be set, whatever answer provider is selected). The model writes a record for each slide: title, cleaned text, equations in LaTeX, a description of any diagram, key concepts, synonyms and questions it answers. Title, agenda and "questions?" slides are skipped. A second call per deck groups slides into topics. A 40-slide lecture takes about 8 requests, and the page shows progress while they run. Every slide picture is sent to OpenRouter during this step.

Records go in `.runtime/knowledge.json` (version 2) and slide pictures in `.runtime/knowledge-slides/`. Replacing or clearing the knowledge base deletes the old pictures. When a photo is answered, the model first picks up to six slides from a catalog of the records (a catalog over 60,000 characters is first narrowed to a few topics). Those slides' records go into the answer prompt, with citations like "(Lecture 4: Optimisation, slide 15)". OpenRouter and Claude Code also receive the original slide pictures after the photo. Codex and Automatic take one picture, so they get the records only. Chats attach slides up to the 8-picture chat limit. Follow-up chat messages do not search the knowledge base.

Press the XIAO's physical button to capture a photo. The app holds that photo in memory and shows it under **Camera photo**, even if you open the token-protected page after capture. You can take another photo while AI works on the previous one; the newest pending photo replaces the previous pending photo. Each successful send gives one short buzz. The earlier answer and ready buzz still arrive. Check the new preview or **Open full-size photo**, then press **Submit photo** after the current answer is ready to start the next AI request. **Discard photo** clears the pending photo; the firmware signals discard with one long buzz. The OV3660 camera captures at 2048 × 1536, and the page preserves up to that resolution. Pending photos are lost if the PC app stops, and submitted photos stay only in open browser tabs until another photo or tab close. The token itself is never shown on the page. The XIAO receives status updates, not photo previews.

The earlier Quick Tunnel launcher below is a fallback only. It **redeploys the live Worker** to a temporary address, so the stable Contabo route will stop working until the Worker is deployed again with `DESKTOP_ORIGIN=https://manu-relay.wiphk.com`.

Start hosting from a normal PowerShell window at the repository root:

```powershell
npm ci --prefix deploy
$env:ACCESSIBLE_AI_TOKEN = '<long random value>'
python scripts/host_cloudflare.py
```

The launcher uses Codex GPT-6.1 Sol. It fails before downloading or deploying anything when the token is missing or invalid, and it never prints the token. Pass `--model` to select another Codex model. Restart the launcher after updating the app; an already-running process keeps its previous code.

If using the virtual environment from setup, substitute `.\.venv\Scripts\python` for `python`. The launcher requires `CLOUDFLARE_API_TOKEN` in its environment with Workers and DNS permissions. Never paste credentials into source, arguments, logs, or chat. It checks that the hostname is unused or already belongs to this Worker; it refuses to replace another service. It downloads the official Windows cloudflared release into ignored `.runtime/` and verifies the published SHA-256 digest on first installation.

Hosting starts the desktop app on loopback port 8765, waits for the correct app page, starts cloudflared, waits for a registered connection and a successful public origin probe, then deploys the Worker with the current origin. A failed probe stops startup instead of reporting success. Open `https://manu.wiphk.com/` on your phone. API credentials are removed from the desktop/connector child environments. The launcher keeps monitoring process liveness; it does not guarantee continuous connector health or uptime.

If Windows cannot resolve a newly generated connector hostname, the health probe retries through Cloudflare DNS-over-HTTPS and connects to a public IPv4 address while preserving TLS certificate verification, the original server name, and the HTTP Host header. This fallback applies only to the generated HTTPS `trycloudflare.com` origin, not arbitrary hosts or certificate failures. No system DNS settings are changed. Timeout messages now include the last HTTP/DNS/app-page error; a registered tunnel is no longer reported generically as a blocked port. The DNS query format follows the [Cloudflare DNS-over-HTTPS documentation](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-json/).

Keep the launcher and PC running. Ctrl+C stops its local child processes, including their process trees on Windows. It leaves the static Worker deployed. On the next run, a new connector is generated, and the Worker is updated. A shutdown or interrupted agent session can stop the local backend even while the static page remains available.

The launcher **changes the live Worker on each start**, including when invoked with `--demo`. Do not use it as an unattended overnight test. Run the following demo-only proxy check instead; it creates a temporary connector and a local Worker, never calls either AI provider, and does not deploy or change the production Worker:

```powershell
python tests/e2e_proxy.py
node --test deploy/worker.test.mjs
```

The proxy test still needs working outbound connectivity, DNS, cloudflared, Node.js, and the installed deployment dependencies. Its setup failure is not a passing browser test. Public deployed acceptance is separate: `python tests/e2e_hosted.py` submits a **real AI image request**. Run it only when provider usage is authorized. It accepts `--token` or reads `ACCESSIBLE_AI_TOKEN` and appends the token to the page URL. `--host-ip` can use an independently verified Cloudflare address for diagnostics without disabling certificate validation; success with that option does not prove ordinary DNS works.
