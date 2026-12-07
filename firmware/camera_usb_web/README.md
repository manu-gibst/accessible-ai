# XIAO camera and button dashboard on this PC

This is the reproducible setup for the **Seeed XIAO ESP32-S3 Sense** camera test. The XIAO stays connected to the Windows PC by USB-C. A small Python program reads its camera frames and button signals over that cable and serves a dashboard at **http://127.0.0.1:8766/**. The PC can keep using its normal Wi-Fi; it never needs to join the XIAO's test Wi-Fi network.

This is a **hardware diagnostic**, not yet the wearable's final wireless firmware. By default, pressing the button changes the dashboard and lights the onboard and external LEDs. You can explicitly enable a local end-to-end demo that sends D1 button photos to Accessible AI on this PC. The local web server listens on `127.0.0.1` only, so the link works on this PC, not on another device. Camera frames stay in memory and are not written to disk.

## What is connected

- XIAO ESP32-S3 Sense, with the Sense camera board fitted and the antenna's tiny U.FL plug pressed onto the XIAO's antenna socket. The flat antenna patch stays attached to its backing; its coax end is a snap connector and is **not soldered**.
- XIAO plugged into the PC with a USB-C **data** cable. USB powers the board for this test. The LiPo, switch, and vibration motor are not needed yet.
- External pushbutton connected between **D1 (GPIO2)** and **GND**. The firmware uses the XIAO's internal pull-up, so the button reads HIGH when released and LOW when pressed. No resistor is needed for this button.
- External capture LED: **D3 (GPIO4) → 330 ohm resistor → LED long leg; LED short leg → GND**. The LED's ground may share the same connected five-hole row as the button jumper that goes to XIAO GND. It must not share the D1 row. This LED is active HIGH.

The user confirmed on 2026-10-27 that the external LED lights on a physical D1 button press.

For a four-leg tactile button on a breadboard, place its body across the center gap, with two legs on each side. Each numbered row of five holes on one side of the gap is connected internally. Put one jumper in an unused hole in the same five-hole row as one button leg, and the other jumper in the row of a leg on the *opposite side of the switch*. The gap and the power rails do not connect those rows. Seat the button and XIAO header pins fully; do not try to fit a jumper into an occupied hole. If unsure which two button legs switch together, use diagonally opposite legs. One jumper goes to XIAO D1, the other to XIAO GND; their colors do not matter.

The dashboard also displays the XIAO's built-in **B** button as a separate test. The onboard user LED lights while either button is held. A brief tap on B is sufficient; holding B during reset can put the ESP32 into download mode.

## First-time software setup

1. Install Arduino IDE and the Espressif **esp32** boards package. This setup was compiled with core `3.3.12`.
2. In Arduino IDE, select board **XIAO_ESP32S3** and **Tools > PSRAM > OPI PSRAM**. Keep USB CDC On Boot enabled so the PC can communicate over USB-C. Select the board's COM port; it was **COM3** on this PC, but may change after reconnecting.
3. Open [`camera_usb_web.ino`](camera_usb_web.ino) in Arduino IDE and upload it. After the upload, leave the XIAO plugged into USB. This USB sketch replaces the earlier `XIAO_Camera_Test` Wi-Fi dashboard firmware, so that Wi-Fi network will no longer appear until the earlier sketch is uploaded again.
4. Install Python 3.11 or newer if needed. From PowerShell in the repository root, create an isolated environment and install the serial library and local app:

   ```powershell
   cd C:\Users\nuras\CS_Projects\accessible-ai
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install pyserial
   .\.venv\Scripts\python.exe -m pip install -e .
   ```

The `.venv` directory is ignored by Git. It was already created with `pyserial` and the app installed on this PC, so repeat step 4 only if the environment is removed.

## Start and use the dashboard

1. Close **Arduino Serial Monitor** and any other program using the XIAO COM port. Only one program can hold that port at a time.
2. In PowerShell at the repository root, start the bridge:

   ```powershell
   .\.venv\Scripts\python.exe scripts\camera_usb_dashboard.py --port COM3
   ```

   Use the current COM port in place of `COM3` if it changed. The terminal should print `XIAO USB dashboard: http://127.0.0.1:8766/`. Keep this terminal running.
3. On **this PC**, open **http://127.0.0.1:8766/** in a browser. The page should say **USB board connected**, show a camera preview, and increase the **frames received** number. The preview refreshes roughly once per second.
4. Briefly press the onboard **B** button. Its card should change to **PRESSED**, its press count should rise, and the event list should record the press and release.
5. Press the breadboard button. The **External button (D1)** card should do the same. The onboard LED should light while the button is held, and the external LED on D3 should light for about **1.5 seconds** after each D1 press. The onboard B button does not trigger the external LED.
6. Press **Ctrl+C** in the bridge's PowerShell terminal to stop it. Unplug the board when finished testing.

After restarting the PC, repeat the bridge command in step 2. If the XIAO is unplugged and replugged while the bridge runs, the bridge retries COM3 automatically. If Windows assigns a different COM port, stop the bridge and restart it with that port. The press counts reset when the XIAO reboots; the page's recent-event list starts empty when reloaded.

## Next step: test a button photo in Accessible AI demo mode

The camera, button, and USB bridge already work. To check that a **button press sends a JPEG through the app's WebSocket**, keep the bridge running and open a **second PowerShell terminal** at the repository root:

```powershell
.\.venv\Scripts\python.exe -m accessible_ai --demo --no-desktop --host 127.0.0.1
```

The app should print `DEMO: uses a fixed response without calling Codex.` This mode does not run model inference or install desktop keyboard hooks. It listens at `ws://127.0.0.1:8765/ws`.

Refresh **http://127.0.0.1:8766/**, check **Send D1 button photos to Accessible AI on this PC**, point the camera at a simple test object, and press the **external D1 button once**. The dashboard waits for a fresh frame, sends that JPEG to the local app, and displays the app's status and fixed demo answer. The onboard B button remains a signal test and does not submit a photo. The send checkbox starts unchecked on every page load; leave it unchecked when you only want the camera/button diagnostic.

On 2026-10-27, the local app in demo mode accepted a JPEG from this XIAO and reached `ready`. The user then confirmed that pressing the physical D1 button with the send checkbox enabled worked too. This verifies the camera, button, USB bridge, WebSocket upload, and demo response together. Keep both terminals running while testing. Ctrl+C in each terminal stops its service.

## Vibration module test

The user received **two** visually identical small vibration motor boards. In the supplied photo, the pins on both boards are labelled **IN** (top), **VCC** (middle), and **GND** (bottom). Only one board is needed; why two were supplied is unknown. Neither has a voltage marking. A [similar mini flat vibration motor module datasheet](https://asset.conrad.com/media10/add/160267/c1/-/en/002380067DS00/adatlap-2380067-iduino-tc-9520268-vibracios-motor-1-db-alkalmas-arduino.pdf) lists a 3.0–5.3 V working range and a 3.7 V starting voltage; this is evidence for the *module type*, not a verified specification for these exact two boards.

A firmware version with a 180 ms D0 HIGH pulse was uploaded, but the motor did not buzz and the button/LED then appeared to stop working. The user removed the motor wiring, and the LED-only firmware was restored. The PC bridge also lost the serial connection after the USB unplug/replug; it was fixed to retry COM3 and has reconnected.

During the LED-only retest, the PC bridge showed the camera connected and streaming. An external button press was detected once, but the next deliberate press was not; the LED stayed off. A temporary D1-to-GND jumper then made the reported D1 press count rise, sometimes while `external_down` still read false, so its contact was not consistently held during that observation. The user subsequently reported that it works. **Remove the temporary jumper before confirming the physical button and external LED together**; a jumper left between D1 and GND bypasses the button.

The user later confirmed the external LED works again and wired one three-pin vibration module. The current firmware has a **separate serial `V` motor test command**: it sets D0 HIGH for 750 ms and then LOW. D0 stays LOW otherwise; the physical button still tests the LED and does not trigger the motor. The dashboard at **http://127.0.0.1:8766/** has a **Test vibrator (0.75 seconds)** button. The firmware compiled and uploaded on COM3, and the dashboard reconnected with camera frames. **The user clicked the test button and confirmed the motor buzzed.** With the module still connected, the user pressed the physical button and confirmed the external LED still lights; the bridge counted the D1 press and continued receiving camera frames.

The connections are **IN → XIAO D0**, **VCC → XIAO 3V3**, and **GND → the same GND connection used by the button and LED**. Unplug USB before changing these wires. Do not connect a bare two-wire motor directly to D0, and do not move module VCC to 5 V as a guess.

The [Seeed XIAO ESP32-S3 pinout](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) identifies D0 as GPIO1 and 3V3 as the regulated output. After the vibration output works, replace the USB bridge with standalone Wi-Fi firmware configured over USB serial; add the LiPo and power switch only after the wireless version is reliable.

## How the connection works

```text
XIAO camera + D1 button --USB-C / COM port--> Python bridge on PC
                                                 |
                                                 +--> http://127.0.0.1:8766/
```

[`camera_usb_web.ino`](camera_usb_web.ino) responds to two USB serial commands: `S` returns JSON button/camera status, and `F` returns one JPEG. Each reply has an `XAIF` marker, a type byte, a 32-bit little-endian payload length, and the payload. [`scripts/camera_usb_dashboard.py`](../../scripts/camera_usb_dashboard.py) keeps the latest JPEG and status in memory, then serves the browser page, `/status`, and `/frame.jpg`. The browser polls for state changes and shows the latest frame. When sending is enabled, browser JavaScript reads one frame and sends `{"type":"image","data":"<base64 JPEG>","prompt":""}` to the app's local `/ws` endpoint. There is no Wi-Fi connection or battery requirement in this path.

This setup was compiled and uploaded to the connected XIAO on **2026-10-27**. The board reported `camera_ready: true`; the local `/status` endpoint reported `connected: true` and increasing frame counts; `/frame.jpg` returned an HTTP 200 JPEG. The external button was previously confirmed on the XIAO-hosted dashboard. Recheck its press count on this USB dashboard after any wiring change.

## If something is not working

| Symptom | Check |
|---|---|
| Browser cannot open `127.0.0.1:8766` | The Python bridge terminal must still be running. Start it with the command above. Use the PC browser; `127.0.0.1` on a phone refers to the phone. |
| `Could not open COM3` or `Access is denied` | Close Arduino Serial Monitor or another bridge process. Check the port in Arduino IDE's **Tools > Port** or Windows Device Manager, then pass that port to `--port`. |
| Page says `Waiting for USB board` | Check the USB-C data cable, COM port, and that the **USB** sketch was uploaded. Wait a few seconds after plugging in. |
| Page stayed at `Waiting for USB board` after unplug/replug | Refresh the page and check `/status`. The current bridge retries the same COM port automatically; if Windows changed the COM number, restart with the new `--port`. |
| `Camera unavailable` or no frames | Verify **OPI PSRAM** is selected and the Sense camera board is seated. Re-upload the USB sketch after changing the board setting. |
| Onboard B works, external button does not | Check the D1-to-GND wiring, the button's position across the breadboard center gap, and that each jumper shares a five-hole row with the intended button leg. Test with a two-second press. |
| D1 press is counted but the external LED does not light | Check that D3 goes through the 330 ohm resistor to the LED's **long** leg, and its short leg reaches a GND row rather than D1. The current USB sketch must be uploaded; older firmware does not drive D3. |
| Frame counter rises but image looks black | Point the camera at a well-lit object and check that its lens is not covered. |
| Browser shows an old page after re-upload | Refresh the browser. The server sends `Cache-Control: no-store`. |
| D1 press appears but no AI demo answer | Confirm the demo app is running on port 8765, refresh the dashboard, and check the send checkbox. Read the **Accessible AI** status shown on the dashboard. Only D1 presses submit photos. |

For the earlier **phone-over-XIAO-Wi-Fi** test, upload [`camera_debug_web.ino`](../camera_debug_web/camera_debug_web.ino), join `XIAO_Camera_Test` on the phone, and open `http://192.168.4.1/`. That test network has no password and anyone in range who joins it can view the camera. The USB setup above is the one to use when you want to keep this PC on its usual Wi-Fi.
