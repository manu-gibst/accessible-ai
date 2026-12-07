#include "esp_camera.h"
#include <ArduinoJson.h>
#include <Preferences.h>
#include <time.h>
#include <WebSocketsClient.h>
#include <WiFi.h>
#include <mbedtls/base64.h>

#include "roots.h"

// XIAO ESP32-S3 Sense. Configure Wi-Fi over USB serial; never put passwords here.
static constexpr int kButtonPin = 2;  // D1, button to GND.
static constexpr int kMotorPin = 1;   // D0, module IN. Module VCC -> 3V3.
static constexpr int kLedPin = 4;     // D3 -> 330 ohm -> LED -> GND.
static constexpr uint32_t kDebounceMs = 30;
static constexpr uint32_t kWifiRetryMs = 15000;
static constexpr uint32_t kClockRetryMs = 15000;
static constexpr time_t kEarliestValidTime = 1600000000;  // 2020-09-13

Preferences preferences;
WebSocketsClient socketClient;
String ssid;
String password;
String serverHost;
uint16_t serverPort = 8765;
bool useTls = false;
String token;
bool cameraReady = false;
bool socketStarted = false;
bool socketConnected = false;
bool awaitingResult = false;
bool captureRequested = false;
bool streamEnabled = false;
bool streamSizeActive = false;
uint32_t lastStreamFrameAt = 0;
bool buttonRaw = false;
bool buttonDown = false;
uint32_t buttonChangedAt = 0;
uint32_t lastWifiAttempt = 0;
uint32_t lastClockAttempt = 0;
uint32_t lastRequestId = 0;
uint32_t baselineRequestId = 0;
uint32_t activeRequestId = 0;
uint32_t ledOffAt = 0;
uint32_t buttonPressCount = 0;
uint32_t ledOnCount = 0;
uint32_t motorOnCount = 0;
char consoleLine[192];
size_t consoleLength = 0;

struct Buzz {
  uint8_t remaining = 0;
  bool on = false;
  uint16_t onMs = 0;
  uint16_t gapMs = 0;
  uint32_t nextAt = 0;
  uint8_t pendingRemaining = 0;
  uint16_t pendingOnMs = 0;
  uint16_t pendingGapMs = 0;
} buzz;

void startBuzzNow(uint8_t pulses, uint16_t onMs, uint16_t gapMs) {
  buzz.remaining = pulses;
  buzz.on = pulses > 0;
  buzz.onMs = onMs;
  buzz.gapMs = gapMs;
  buzz.nextAt = millis() + onMs;
  digitalWrite(kMotorPin, buzz.on ? HIGH : LOW);
  if (buzz.on) ++motorOnCount;
}

void startBuzz(uint8_t pulses, uint16_t onMs, uint16_t gapMs = 140) {
  const bool finishingPreviousPattern =
      buzz.nextAt && static_cast<int32_t>(millis() - buzz.nextAt) < 0;
  if (buzz.remaining || buzz.on || finishingPreviousPattern) {
    buzz.pendingRemaining = pulses;
    buzz.pendingOnMs = onMs;
    buzz.pendingGapMs = gapMs;
    return;
  }
  startBuzzNow(pulses, onMs, gapMs);
}

void updateOutputs() {
  const uint32_t now = millis();
  if (ledOffAt && static_cast<int32_t>(now - ledOffAt) >= 0) {
    ledOffAt = 0;
    digitalWrite(kLedPin, LOW);
  }
  if (buzz.remaining && static_cast<int32_t>(now - buzz.nextAt) >= 0) {
    if (buzz.on) {
      digitalWrite(kMotorPin, LOW);
      buzz.on = false;
      --buzz.remaining;
      buzz.nextAt = now + buzz.gapMs;
    } else {
      digitalWrite(kMotorPin, HIGH);
      ++motorOnCount;
      buzz.on = true;
      buzz.nextAt = now + buzz.onMs;
    }
  }
  if (!buzz.remaining && !buzz.on && buzz.pendingRemaining &&
      static_cast<int32_t>(now - buzz.nextAt) >= 0) {
    const uint8_t pulses = buzz.pendingRemaining;
    const uint16_t onMs = buzz.pendingOnMs;
    const uint16_t gapMs = buzz.pendingGapMs;
    buzz.pendingRemaining = 0;
    startBuzzNow(pulses, onMs, gapMs);
  }
}

void updateButton() {
  const uint32_t now = millis();
  const bool raw = digitalRead(kButtonPin) == LOW;
  if (raw != buttonRaw) {
    buttonRaw = raw;
    buttonChangedAt = now;
  }
  if (buttonDown != buttonRaw && now - buttonChangedAt >= kDebounceMs) {
    buttonDown = buttonRaw;
    if (buttonDown) {
      ++buttonPressCount;
      captureRequested = true;
    }
  }
}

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
  streamEnabled = false;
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

camera_config_t cameraConfig() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = 15;
  config.pin_d1 = 17;
  config.pin_d2 = 18;
  config.pin_d3 = 16;
  config.pin_d4 = 14;
  config.pin_d5 = 12;
  config.pin_d6 = 11;
  config.pin_d7 = 48;
  config.pin_xclk = 10;
  config.pin_pclk = 13;
  config.pin_vsync = 38;
  config.pin_href = 47;
  config.pin_sccb_sda = 40;
  config.pin_sccb_scl = 39;
  config.pin_pwdn = -1;
  config.pin_reset = -1;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_QXGA;
  config.jpeg_quality = 10;
  config.fb_count = 1;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  return config;
}

void initializeCamera() {
  if (!psramFound()) {
    Serial.println("Camera init failed: PSRAM unavailable");
    return;
  }
  camera_config_t config = cameraConfig();
  const esp_err_t result = esp_camera_init(&config);
  cameraReady = result == ESP_OK;
  Serial.printf("Camera init result: 0x%x\n", static_cast<unsigned>(result));
  if (cameraReady) {
    sensor_t *sensor = esp_camera_sensor_get();
    if (!sensor || sensor->set_hmirror(sensor, !sensor->status.hmirror) != 0)
      Serial.println("Camera mirror setting failed");
  }
}

void onSocketEvent(WStype_t type, uint8_t *payload, size_t length) {
  if (type == WStype_ERROR) {
    Serial.println("WS error");
    return;
  }
  if (type == WStype_CONNECTED) {
    socketConnected = true;
    activeRequestId = 0;
    lastRequestId = 0;  // A restarted PC server starts numbering requests from zero.
    Serial.println("WS connected");
    return;
  }
  if (type == WStype_DISCONNECTED) {
    socketConnected = false;
    streamEnabled = false;
    Serial.println("WS disconnected");
    if (awaitingResult || activeRequestId) {
      startBuzz(1, 800);
    }
    awaitingResult = false;
    activeRequestId = 0;
    return;
  }
  if (type != WStype_TEXT) return;

  JsonDocument filter;
  filter["type"] = true;
  filter["phase"] = true;
  filter["request_id"] = true;
  filter["enabled"] = true;
  JsonDocument document;
  if (deserializeJson(document, payload, length,
                      DeserializationOption::Filter(filter))) return;
  const char *messageType = document["type"] | "";
  if (strcmp(messageType, "stream_control") == 0) {
    streamEnabled = document["enabled"] | false;
    Serial.printf("Camera stream %s\n", streamEnabled ? "on" : "off");
    return;
  }
  if (strcmp(messageType, "error") == 0) {
    if (awaitingResult) {
      awaitingResult = false;
      startBuzz(1, 800);
      Serial.println("Request rejected by server");
    }
    return;
  }
  if (strcmp(messageType, "camera_submitted") == 0) {
    const uint32_t id = document["request_id"] | 0u;
    if (!awaitingResult || id == 0 || id <= baselineRequestId) return;
    awaitingResult = false;
    activeRequestId = id;
    if (id > lastRequestId) lastRequestId = id;
    startBuzz(1, 350, 500);
    Serial.printf("Request %lu accepted\n", static_cast<unsigned long>(id));
    return;
  }
  if (strcmp(messageType, "status") != 0) return;
  const uint32_t id = document["request_id"] | 0u;
  if (id > lastRequestId) lastRequestId = id;
  const char *phase = document["phase"] | "";
  if (strcmp(phase, "generating") == 0) {
    if (!awaitingResult || id <= baselineRequestId || id == activeRequestId) return;
    awaitingResult = false;
    activeRequestId = id;
    startBuzz(1, 350, 500);
    Serial.printf("Request %lu accepted\n", static_cast<unsigned long>(id));
  } else if (strcmp(phase, "ready") == 0 || strcmp(phase, "done") == 0) {
    if (id != activeRequestId) return;
    activeRequestId = 0;
    startBuzz(2, 350, 200);
    Serial.printf("Request %lu ready\n", static_cast<unsigned long>(id));
  } else if (strcmp(phase, "error") == 0) {
    if (id != activeRequestId) return;
    activeRequestId = 0;
    startBuzz(1, 800);
    Serial.printf("Request %lu failed\n", static_cast<unsigned long>(id));
  }
}

void connectWifi() {
  if (ssid.isEmpty() || password.isEmpty()) return;
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(ssid.c_str(), password.c_str());
  lastWifiAttempt = millis();
  Serial.println("Wi-Fi connection started");
}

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

void handleCommand(const String &line) {
  if (line == "help") {
    Serial.println("Commands: status, signals, camera retry, wifi <ssid>|<password>, server <host>, port <number>, tls on|off, token <value>|clear, capture, buzz, led, help");
  } else if (line == "status") {
    printStatus();
  } else if (line == "signals") {
    Serial.printf("signals button=%u presses=%lu led=%u led_on=%lu motor=%u motor_on=%lu\n",
                  digitalRead(kButtonPin) == LOW ? 1u : 0u,
                  static_cast<unsigned long>(buttonPressCount),
                  digitalRead(kLedPin) == HIGH ? 1u : 0u,
                  static_cast<unsigned long>(ledOnCount),
                  digitalRead(kMotorPin) == HIGH ? 1u : 0u,
                  static_cast<unsigned long>(motorOnCount));
  } else if (line == "camera retry") {
    if (!cameraReady) initializeCamera();
    Serial.println(cameraReady ? "Camera ready" : "Camera still unavailable");
  } else if (line.startsWith("wifi ")) {
    const int separator = line.indexOf('|', 5);
    if (separator < 0) {
      Serial.println("ERR use wifi <ssid>|<password>");
      return;
    }
    String newSsid = line.substring(5, separator);
    String newPassword = line.substring(separator + 1);
    if (newSsid.isEmpty() || newSsid.length() > 32 ||
        newPassword.length() < 8 || newPassword.length() > 63) {
      Serial.println("ERR SSID must be 1-32 bytes and password 8-63 bytes");
      return;
    }
    ssid = newSsid;
    password = newPassword;
    preferences.putString("ssid", ssid);
    preferences.putString("password", password);
    resetSocket();
    WiFi.disconnect();
    connectWifi();
    Serial.println("OK Wi-Fi saved");  // Never echo the password.
  } else if (line.startsWith("server ")) {
    String host = line.substring(7);
    host.trim();
    if (host.isEmpty() || host.length() > 100 || host.indexOf(' ') >= 0) {
      Serial.println("ERR invalid host");
      return;
    }
    serverHost = host;
    preferences.putString("host", serverHost);
    resetSocket();
    Serial.println("OK server saved");
  } else if (line.startsWith("port ")) {
    const long value = line.substring(5).toInt();
    if (value < 1 || value > 65535) {
      Serial.println("ERR invalid port");
      return;
    }
    serverPort = static_cast<uint16_t>(value);
    preferences.putUShort("port", serverPort);
    resetSocket();
    Serial.println("OK port saved");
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
  } else if (line == "capture") {
    captureRequested = true;
    Serial.println("OK capture requested");
  } else if (line == "buzz") {
    startBuzz(2, 500, 200);
    Serial.println("OK buzz");
  } else if (line == "led") {
    digitalWrite(kLedPin, HIGH);
    ++ledOnCount;
    ledOffAt = millis() + 3000;
    Serial.println("OK led");
  } else if (!line.isEmpty()) {
    Serial.println("ERR unknown command; type help");
  }
}

void serviceConsole() {
  while (Serial.available()) {
    const char character = static_cast<char>(Serial.read());
    if (character == '\r') continue;
    if (character == '\n') {
      consoleLine[consoleLength] = '\0';
      handleCommand(String(consoleLine));
      consoleLength = 0;
    } else if (consoleLength + 1 < sizeof(consoleLine)) {
      consoleLine[consoleLength++] = character;
    } else {
      consoleLength = 0;
      Serial.println("ERR command too long");
    }
  }
}

void sendPhoto() {
  captureRequested = false;
  if (!cameraReady || WiFi.status() != WL_CONNECTED || !socketConnected) {
    Serial.println("Capture unavailable: camera, Wi-Fi, or server");
    startBuzz(1, 800);
    return;
  }
  digitalWrite(kLedPin, HIGH);
  ++ledOnCount;
  ledOffAt = millis() + 1500;
  const bool galleryCapture = streamEnabled;
  if (streamSizeActive) {
    sensor_t *sensor = esp_camera_sensor_get();
    if (!sensor || sensor->set_framesize(sensor, FRAMESIZE_QXGA) != 0) {
      Serial.println("Capture failed: could not switch to high resolution");
      startBuzz(1, 800);
      return;
    }
    streamSizeActive = false;
  }
  camera_fb_t *stale = esp_camera_fb_get();
  if (stale) esp_camera_fb_return(stale);
  camera_fb_t *frame = esp_camera_fb_get();
  if (!frame) {
    startBuzz(1, 800);
    return;
  }
  static constexpr char kNormalPrefix[] = "{\"type\":\"image\",\"data\":\"";
  static constexpr char kGalleryPrefix[] = "{\"type\":\"capture_photo\",\"data\":\"";
  static constexpr char kSuffix[] = "\",\"prompt\":\"\"}";
  const char *prefix = galleryCapture ? kGalleryPrefix : kNormalPrefix;
  const size_t prefixLength = strlen(prefix);
  const size_t encodedCapacity = 4 * ((frame->len + 2) / 3) + 1;
  const size_t capacity = prefixLength + encodedCapacity + sizeof(kSuffix);
  char *message = static_cast<char *>(ps_malloc(capacity));
  size_t encodedLength = 0;
  if (message) memcpy(message, prefix, prefixLength);
  const int result = message ?
      mbedtls_base64_encode(reinterpret_cast<unsigned char *>(message + prefixLength),
                            encodedCapacity, &encodedLength, frame->buf, frame->len) : -1;
  esp_camera_fb_return(frame);
  if (result != 0) {
    free(message);
    Serial.println("Capture failed: no image buffer");
    startBuzz(1, 800);
    return;
  }
  memcpy(message + prefixLength + encodedLength, kSuffix, sizeof(kSuffix) - 1);
  const size_t totalLength = prefixLength + encodedLength + sizeof(kSuffix) - 1;
  baselineRequestId = lastRequestId;
  awaitingResult = !galleryCapture;
  const bool sent = socketClient.sendTXT(reinterpret_cast<uint8_t *>(message), totalLength);
  free(message);
  if (!sent) {
    awaitingResult = false;
    Serial.println("Photo send failed");
    startBuzz(1, 800);
  } else {
    Serial.printf("Photo sent (%u bytes JPEG)\n", static_cast<unsigned>(totalLength));
    startBuzz(1, 350, 300);
  }
}

void serviceStream() {
  if (!cameraReady || !socketConnected) return;
  sensor_t *sensor = esp_camera_sensor_get();
  if (!streamEnabled) {
    if (streamSizeActive && sensor && sensor->set_framesize(sensor, FRAMESIZE_QXGA) == 0)
      streamSizeActive = false;
    return;
  }
  if (!streamSizeActive) {
    if (!sensor || sensor->set_framesize(sensor, FRAMESIZE_QVGA) != 0) {
      Serial.println("Camera stream failed: could not switch resolution");
      streamEnabled = false;
      return;
    }
    streamSizeActive = true;
    lastStreamFrameAt = 0;
  }
  if (captureRequested || (lastStreamFrameAt && millis() - lastStreamFrameAt < 500)) return;
  lastStreamFrameAt = millis();
  camera_fb_t *frame = esp_camera_fb_get();
  if (!frame) return;
  static constexpr char kPrefix[] = "{\"type\":\"stream_frame\",\"data\":\"";
  static constexpr char kSuffix[] = "\"}";
  const size_t encodedCapacity = 4 * ((frame->len + 2) / 3) + 1;
  const size_t capacity = sizeof(kPrefix) - 1 + encodedCapacity + sizeof(kSuffix);
  char *message = static_cast<char *>(ps_malloc(capacity));
  size_t encodedLength = 0;
  if (message) memcpy(message, kPrefix, sizeof(kPrefix) - 1);
  const int result = message ?
      mbedtls_base64_encode(reinterpret_cast<unsigned char *>(message + sizeof(kPrefix) - 1),
                            encodedCapacity, &encodedLength, frame->buf, frame->len) : -1;
  esp_camera_fb_return(frame);
  if (result != 0) { free(message); return; }
  memcpy(message + sizeof(kPrefix) - 1 + encodedLength, kSuffix, sizeof(kSuffix) - 1);
  socketClient.sendTXT(reinterpret_cast<uint8_t *>(message),
                       sizeof(kPrefix) - 1 + encodedLength + sizeof(kSuffix) - 1);
  free(message);
}

void setup() {
  Serial.begin(115200);
  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(kMotorPin, OUTPUT);
  pinMode(kLedPin, OUTPUT);
  digitalWrite(kMotorPin, LOW);
  digitalWrite(kLedPin, LOW);
  preferences.begin("accessible-ai", false);
  ssid = preferences.getString("ssid", "");
  password = preferences.getString("password", "");
  serverHost = preferences.getString("host", "");
  serverPort = preferences.getUShort("port", 8765);
  useTls = preferences.getBool("tls", false);
  token = preferences.getString("token", "");
  initializeCamera();
  Serial.println(cameraReady ? "Camera ready" : "Camera failed; check PSRAM and Sense board");
  delay(1000);  // Avoid simultaneous camera and Wi-Fi power peaks.
  connectWifi();
  Serial.println("USB settings ready. Type help or status.");
}

void loop() {
  serviceConsole();
  updateButton();
  updateOutputs();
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
  if (captureRequested) sendPhoto();
  serviceStream();
  delay(5);
}
