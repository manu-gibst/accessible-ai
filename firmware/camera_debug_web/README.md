# XIAO camera and button test

This Arduino sketch hosts a local diagnostic page on the Seeed XIAO ESP32-S3 Sense. It previews the camera and shows the external D1 button and onboard B button states, press counts, and recent events. It does not send images to the Accessible AI desktop app.

1. In Arduino IDE, choose **XIAO_ESP32S3** and **OPI PSRAM**, then upload `camera_debug_web.ino` over USB. Keep the board USB powered.
2. Connect a phone to the board's **XIAO_Camera_Test** Wi-Fi network. If the phone says there is no internet, stay connected.
3. Open **http://192.168.4.1/** in the phone browser.
4. Press the onboard B button, then press the external button wired between **D1** and **GND**. The page should show each press and release. The onboard LED also lights while a button is held.

The test Wi-Fi network has no password. Anyone within its range can view the camera preview. Use it only for a short test, point the camera at a safe scene, and unplug the board afterward.
