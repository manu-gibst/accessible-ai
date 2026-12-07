# XIAO wireless camera client

This is the next stage after [`camera_usb_web`](../camera_usb_web/README.md). The Seeed XIAO ESP32-S3 Sense stays USB-powered during this test, but the photo travels over a shared 2.4 GHz Wi-Fi network to the Accessible AI app on the PC. The PC does not join a Wi-Fi network created by the XIAO.

## Hardware and behavior

- Camera and antenna remain attached. Button: **D1 to GND**. LED: **D3 through 330 Ω to the LED long leg; short leg to GND**. One three-pin motor module: **IN to D0, VCC to 3V3, GND to GND**. The user verified the LED and motor separately with the USB diagnostic sketch.
- Pressing D1 captures a fresh JPEG and sends `{"type":"image","data":"<base64 JPEG>","prompt":""}` to the configured WebSocket (`wss://manu.wiphk.com/ws` for the hosted setup). The server holds the photo in memory and shows it on the app page. Another press before submission replaces that pending photo. You may take a new photo while AI is generating the previous answer; its ready buzz still arrives. **The next AI request starts only when the user presses Submit photo under Camera photo after the current answer is ready.**
- With **Camera capturing mode** switched on in the app page, the XIAO sends 320 × 240 preview frames about twice a second to subscribed viewers. D1 temporarily switches the sensor back to QXGA, sends a separate `capture_photo` message, and resumes preview. Those photos are saved in the PC gallery until removed; the old staged-photo behavior applies when no viewer subscribes to the stream.
- The OV3660 camera now captures at QXGA (2048 × 1536), with JPEG quality 10. The firmware reverses the sensor's default horizontal mirror setting after camera initialization so printed text should read normally. The app page preserves up to 2048 × 1536 pixels in its photo preview. Larger photos take longer to transfer than the earlier UXGA (1600 × 1200) captures.
- Motor signals: **one short buzz** after each photo is sent, **one short buzz** when Submit photo starts the AI request, **two short buzzes** when the answer is ready, **one long buzz** for an error, unavailable connection, discarded photo, or busy server. The firmware still commands D3 during capture, but the current soldered build omits the external LED.
- Wi-Fi settings are saved in the XIAO's nonvolatile Preferences storage by a USB serial command. They are not in the sketch or this repository. The firmware prints connection state, never the password, JPEG, or answer text.
- Local mode without `ACCESSIBLE_AI_TOKEN` has **no login or pairing**. Anyone who can reach its listening address can send an image and see the current answer. Hosted mode requires the shared token.

## Local signal monitor

With this wireless firmware on the XIAO and USB connected to the PC, run the signal monitor in another PowerShell window:

```powershell
.\.venv\Scripts\python.exe scripts\camera_wifi_dashboard.py --port COM3
```

Open `http://127.0.0.1:8766/` on this PC, or use the one-command launcher `debug-camera.cmd` from the repository root. It shows the low-resolution live camera preview from the local app server on port 8765, D1 button input and press count, D3 LED output command and on count, D0 motor output command and pulse count, camera/Wi-Fi/WebSocket state, and an event log. **Retry camera probe** asks the XIAO to reinitialize its sensor over USB. The LED and motor test buttons do not take a photo or call the model. While preview is active, a physical button press saves a high-resolution photo to the PC gallery. The monitor listens only on PC loopback; it keeps only the newest preview frame in memory and does not log images, answers, Wi-Fi passwords, or access tokens. Only one program can own COM3 at a time; close the monitor before opening Arduino Serial Monitor or uploading firmware.

**HIGH means the XIAO commanded an output on; it does not measure current through a wire.** If D3 shows HIGH while the external LED stays dark, check the D3 → 330 Ω resistor → LED → GND connections. The LED and motor worked again after the intermittent contact, and the user confirmed the page and both outputs worked. The three-second `led` USB command and `signals` telemetry remain available for future checks.

## Network options

The XIAO uses 2.4 GHz Wi-Fi. The sketch supports two server modes:

- **Local plain `ws://<host>:<port>/ws`** — the PC and XIAO share a network, such as a phone hotspot that the PC has joined.
- **Cross-network `wss://manu.wiphk.com/ws?token=…` on port 443** — the XIAO uses a phone hotspot while the PC stays on campus Wi-Fi. The PC runs an outbound reverse SSH connector to Contabo, which serves the fixed HTTPS relay behind the Cloudflare Worker. The app binds `127.0.0.1`.

Both modes send the same `{"type":"image","data":"<base64 JPEG>","prompt":""}` message. `wss` also sends the shared access token and verifies Cloudflare's certificate against the GTS Root R4 and ISRG Root X1 roots embedded in `roots.h`. The XIAO syncs its clock over SNTP after Wi-Fi connects, because certificate validity checks need the correct time.

For the local mode, obtain the PC's IPv4 address in PowerShell and use it as `--host`:

```powershell
Get-NetIPAddress -InterfaceAlias 'Wi-Fi' -AddressFamily IPv4 | Select-Object -ExpandProperty IPAddress
```

Do not use `127.0.0.1`, which would refer to the XIAO itself.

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

As of 2026-10-29 the stable Worker path uses Contabo and the hosted camera requires manual submission. Start the PC side with `.\.venv\Scripts\python.exe scripts\host_contabo.py --no-desktop --manual-camera-submit` after loading `ACCESSIBLE_AI_TOKEN` from the Windows user environment. This launcher does not redeploy the Worker. For a model-free test, add `--demo`. The XIAO is already provisioned for `manu.wiphk.com:443`; see [the Contabo deployment record](../../deploy/contabo/README.md).

## Compile and upload

The Windows Arduino IDE includes `arduino-cli.exe` at the path used below. Use board **XIAO_ESP32S3**, **OPI PSRAM**, and USB CDC serial. This sketch was compiled with ESP32 core 3.3.12, WebSockets 2.7.2, and ArduinoJson 7.4.3. The libraries were installed locally with `arduino-cli lib install WebSockets ArduinoJson`. Because this PC's Arduino sketchbook is under a Unicode OneDrive path, the CLI compiler needed ASCII-path copies in `.runtime/arduino-libraries`; that folder is ignored by Git.

Close the USB dashboard on port 8766 and any Serial Monitor before upload so COM3 is free. From the repository root:

```powershell
$cli = 'C:\Users\nuras\AppData\Local\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe'
& $cli compile --fqbn esp32:esp32:XIAO_ESP32S3:PSRAM=opi --libraries .runtime\arduino-libraries firmware\camera_wifi_client
& $cli upload --fqbn esp32:esp32:XIAO_ESP32S3:PSRAM=opi --port COM3 firmware\camera_wifi_client
```

The upload replaces the USB camera dashboard firmware. The old dashboard at port 8766 will then say it is waiting for the board; that is expected. Re-upload [`camera_usb_web.ino`](../camera_usb_web/camera_usb_web.ino) to restore that USB test.

## Start the local demo and provision Wi-Fi

Use a separate PowerShell window for the demo app. If another Accessible AI app is already using port 8765, stop it first. The demo avoids model calls and desktop keyboard hooks:

```powershell
.\.venv\Scripts\python.exe -m accessible_ai --demo --no-desktop --host 0.0.0.0
```

The app must listen on `0.0.0.0` so the XIAO can reach it via the PC's hotspot IP. Windows Firewall may ask whether to allow Python on the hotspot network. The local demo page is at `http://<PC hotspot IP>:8765/`; it shows the captured photo and answer when the page is open before the button press. The photo appears only after each capture, not as a continuous video stream.

Provision the XIAO over USB with the hotspot name and PC hotspot IP. The script prompts for the hotspot password with hidden input. **Enter the password locally in the terminal; do not add it to any command, file, or Git commit.**

```powershell
.\.venv\Scripts\python.exe scripts\provision_xiao_wifi.py --device-port COM3 --ssid '<phone hotspot name>' --host <PC hotspot IPv4>
```

The script saves the Wi-Fi and server values in the XIAO, prints only confirmation and connection status, and exits. If the PC hotspot IP changes later, run it again with the new IP. If the COM number changes, adjust `--device-port`.

With the demo app running and the XIAO joined to the hotspot, press the physical D1 button once. Expect the LED during capture, one short buzz on accepted upload, and two short buzzes when the demo answer is ready. The app's phone page on the PC can show the resulting status and answer; the demo response is fixed and makes no model request. To see the XIAO's own connection messages, close the provisioner and open Arduino Serial Monitor on the same COM port at 115200 baud. The serial commands are `help`, `status`, `signals`, `capture`, `wifi <ssid>|<password>`, `server <host>`, `port <number>`, `tls on|off`, `token <value>|clear`, `buzz`, and `led`. `status` reports `tls=`, `auth=`, and `clock=` but never the token; `signals` reports button and output states and counts; `buzz` runs a two-pulse motor self-test; `led` turns D3 on for three seconds. Use the provisioner for passwords and tokens.

## If the connection does not work

| Symptom | Check |
|---|---|
| Wi-Fi remains disconnected | Confirm the phone hotspot is set to 2.4 GHz/compatibility mode, the hotspot name and password, and that the phone is in range. |
| Wi-Fi connects but WebSocket does not | Confirm the PC joined the same hotspot, the stored `server` IP is the PC's current Wi-Fi IPv4, the demo app uses `--host 0.0.0.0`, and Windows Firewall permits the connection on that network. |
| `ws=disconnected` with `tls=on` | Check the token, port 443, the tunnel URL, and `clock=ok`. `clock=waiting` means SNTP has not synced; the TLS certificate check will fail. |
| HTTP 401 on the phone page | Append `?token=<your ACCESSIBLE_AI_TOKEN>` to the page URL. |
| TLS fails after a certificate authority change | Update `roots.h` with the new root and reflash. |
| Camera error | Confirm OPI PSRAM, the camera ribbon socket, and the Sense board-to-board connector. The Wi-Fi antenna is unrelated to camera detection. |
| Long buzz on button press | The camera, Wi-Fi, or server is unavailable. Read `status` over USB. |
| LED lights but no accepted buzz | Look for `Photo sent` and `WS connected` in Serial Monitor. Check the demo server and hotspot; photo bytes and answer text are never logged by the firmware. |

Do not attach the LiPo or move the build off USB power until wireless capture and status buzzes work reliably.

On 2026-11-03, the connected XIAO reported camera probe error `0x106` while Wi-Fi and WebSocket were connected. An older USB camera sketch also failed. A temporary USB diagnostic generated XCLK at 10 MHz and 20 MHz, found SDA and SCL idle high, and received no camera-bus acknowledgment at either clock rate after the Sense board was reseated. The wireless firmware was restored afterward. Inspect the ribbon and board-to-board contacts or test a spare camera module; changing the server or hotspot cannot resolve this sensor-bus failure.

The purchased three-pin SS-12D00 slide switch was tested with the battery, LED, and 330 Ω resistor to identify its ON position. Do not use it in the battery power path: common SS-12D00 variants are rated 0.3 A DC, below Seeed's reported 366 mA Sense camera capture peak. A documented switch rated at least 1 A DC and confirmation of the protected cell's discharge rating are needed before connecting the LiPo. A temporary enclosure can be built around the present USB-powered camera while those battery parts are resolved.

## Progress on this PC (2026-10-27)

The wireless sketch compiled and uploaded to the XIAO on COM3. Its serial `status` response reported `camera=ready`. The hotspot credentials were sent over USB and saved in the board without writing the password into the repository. Once the phone hotspot appeared, the XIAO joined it and received `172.20.10.2`. Windows was still on campus Wi-Fi: its saved profile for the phone hotspot required WPA3, while the phone now advertised WPA2 in compatibility mode. The stale Windows profile was removed; reconnect Windows to the phone hotspot so it creates a current WPA2 profile. The cross-network `wss://` path was tested end-to-end on 2026-10-28. The XIAO was on the phone hotspot (`172.20.10.2`) while the PC stayed on campus Wi-Fi with ProtonVPN. A direct Quick Tunnel (`https://<random>.trycloudflare.com`) carried `wss://…:443/ws` with the stored access token; the firmware reported `wifi=connected`, `tls=on`, `auth=yes`, `clock=ok`, and `ws=connected`. Pressing D1 sent 15–17 KB JPEGs; the app published `generating` then `ready`, and the serial log showed `Request N accepted` then `Request N ready` for each press. The user confirmed the motor: one buzz when accepted, then two buzzes when ready.

Two issues were found and fixed during the test:

- The demo provider finished before the app's 0.1 s status publisher ran, so `generating` was skipped and the accepted buzz never fired. The app now publishes the `generating` snapshot immediately when a request starts.
- The original 110/120 ms motor pulses were not perceptible, although the motor worked with the USB dashboard's 750 ms test. The wireless pulses are now 350 ms, and the ready pattern is queued after the accepted buzz instead of replacing it, so a fast answer still produces one buzz then two.

The stable `manu.wiphk.com` Worker path was deployed on 2026-10-28 and a synthetic JPEG passed through the Worker and Contabo relay to the demo app. The XIAO reports `wifi=connected`, `ws=connected`, `tls=on`, `auth=yes`, and `clock=ok` against the stable hostname. A controlled XIAO capture sent a 17 KB JPEG and logged `Request 8 accepted` then `Request 8 ready`. The first physical-button test felt like one long buzz then one short because the accepted and first ready pulses could be only 140 ms apart. The firmware now holds a 500 ms gap before the ready pattern and queues it even when the accepted pulse has just ended; it compiled and was flashed to COM3. The user confirmed the new physical pattern: one accepted buzz, then two distinct ready buzzes. The demo was stopped and the normal app started; the public WebSocket and XIAO connection both remained up. The access token travels in the WebSocket query string, so Cloudflare logs and the hosted page URL can contain it. Verified TLS depends on the embedded GTS Root R4/ISRG Root X1 roots; a CA rotation needs a firmware update. The LiPo is still not connected, and the PC plus SSH connector must stay running. The earlier direct Quick Tunnel path remains a fallback but uses a changing hostname.

The camera was subsequently changed from VGA to UXGA (1600 × 1200), and its sensor mirror setting was reversed. The server now preserves that resolution in the website preview and offers an **Open full-size photo** link. The firmware compiled and was flashed to COM3; the browser and preview tests passed. The user then confirmed that a live photo looked good with the new resolution and orientation.

JPEG quality was then changed from 12 to 10 at the same 1600 × 1200 resolution. The sketch compiled and was flashed to COM3. After the reset, USB status reported `camera=ready`, `wifi=connected`, and `ws=connected`. The quality difference has not yet been judged from a new photo.

On 2026-10-29 the OV3660 capture was increased to QXGA (2048 × 1536) while keeping JPEG quality 10. The app now normalizes and previews images up to 2048 pixels per side. The firmware compiled and flashed to COM3, and a live capture through `manu.wiphk.com` produced a 2048 × 1536 preview. The test photo was discarded without invoking AI. The first connectivity check occurred while the phone hotspot was off; Wi-Fi and WebSocket reconnected after it was turned on.
