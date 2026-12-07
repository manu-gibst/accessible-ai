#include "esp_camera.h"
#include "esp_http_server.h"
#include <WebServer.h>
#include <WiFi.h>

// USB-powered hardware diagnostic for Seeed XIAO ESP32-S3 Sense.
// This serves a local camera preview and button states; it sends no image to the PC app.
static constexpr int kExternalButtonPin = 2;  // XIAO D1, active LOW.
static constexpr int kBootButtonPin = 0;      // Onboard B button, active LOW.
static constexpr int kUserLedPin = 21;        // Onboard user LED, active LOW.
static constexpr char kApName[] = "XIAO_Camera_Test";

static WebServer pageServer(80);
static httpd_handle_t streamServer = nullptr;
static volatile uint32_t frameCount = 0;
static volatile uint32_t lastFrameBytes = 0;
static bool cameraReady = false;
static bool webReady = false;
static String lastEvent = "Waiting for a button press";

struct ButtonState {
  bool rawDown = false;
  bool stableDown = false;
  uint32_t changedAt = 0;
  uint32_t pressCount = 0;
};

static ButtonState externalButton;
static ButtonState bootButton;

static const char kPage[] PROGMEM = R"HTML(
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>XIAO Camera Test</title>
  <style>
    :root{color-scheme:dark;font:16px system-ui,sans-serif;background:#10151f;color:#edf3ff}
    *{box-sizing:border-box}body{margin:0;padding:20px;max-width:960px;margin-inline:auto}
    h1{font-size:1.5rem;margin:.2rem 0}.muted{color:#a9b9d0}
    .panel{background:#1c2635;border:1px solid #36465b;border-radius:14px;padding:16px;margin-top:16px}
    .camera{width:100%;aspect-ratio:4/3;object-fit:contain;background:#080b10;border-radius:9px}
    .grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .state{font-size:1.25rem;font-weight:700}.down{color:#72efa9}.up{color:#c5d3e6}
    .count{font-size:.9rem;color:#a9b9d0;margin-top:6px}
    #events{margin:0;padding-left:22px;max-height:190px;overflow:auto;line-height:1.7}
    @media(max-width:540px){body{padding:12px}.grid{grid-template-columns:1fr}}
  </style>
</head>
<body>
  <h1>XIAO Camera Test</h1>
  <div class="muted" id="connection">Connecting to board...</div>
  <section class="panel">
    <img class="camera" id="camera" alt="Live camera preview">
    <div class="count" id="frames">Waiting for video...</div>
  </section>
  <section class="grid">
    <div class="panel"><div>External button · D1</div><div class="state up" id="external">Waiting...</div><div class="count" id="externalCount"></div></div>
    <div class="panel"><div>Onboard B button</div><div class="state up" id="boot">Waiting...</div><div class="count" id="bootCount"></div></div>
  </section>
  <section class="panel"><strong>Events</strong><ol id="events"></ol></section>
  <p class="muted">This is a hardware test. The preview is not sent to Accessible AI.</p>
  <script>
    const camera = document.getElementById('camera');
    camera.src = `http://${location.hostname}:81/stream`;
    camera.onerror = () => { document.getElementById('frames').textContent = 'Camera stream disconnected. Reload the page.'; };
    let previous = null;
    function addEvent(message) {
      const item = document.createElement('li');
      item.textContent = `${new Date().toLocaleTimeString()} — ${message}`;
      const list = document.getElementById('events');
      list.prepend(item);
      while (list.children.length > 30) list.lastElementChild.remove();
    }
    function setButton(id, countId, down, presses) {
      const element = document.getElementById(id);
      element.textContent = down ? 'PRESSED' : 'Released';
      element.className = `state ${down ? 'down' : 'up'}`;
      document.getElementById(countId).textContent = `${presses} press${presses === 1 ? '' : 'es'}`;
    }
    async function poll() {
      try {
        const response = await fetch('/status', {cache: 'no-store'});
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const current = await response.json();
        document.getElementById('connection').textContent = 'Board connected · 192.168.4.1';
        document.getElementById('frames').textContent = `${current.frames} JPEG frames · latest ${current.frame_bytes} bytes`;
        setButton('external', 'externalCount', current.external_down, current.external_presses);
        setButton('boot', 'bootCount', current.boot_down, current.boot_presses);
        if (previous === null) addEvent('Connected to XIAO');
        else {
          if (current.external_presses > previous.external_presses) addEvent('BUTTON PRESSED · D1');
          if (previous.external_down && !current.external_down) addEvent('BUTTON RELEASED · D1');
          if (current.boot_presses > previous.boot_presses) addEvent('BUTTON PRESSED · onboard B');
          if (previous.boot_down && !current.boot_down) addEvent('BUTTON RELEASED · onboard B');
        }
        previous = current;
      } catch (error) {
        document.getElementById('connection').textContent = 'Waiting for board connection...';
        previous = null;
      }
    }
    poll(); setInterval(poll, 250);
  </script>
</body>
</html>
)HTML";

static camera_config_t cameraConfig() {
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
  config.frame_size = FRAMESIZE_VGA;
  config.jpeg_quality = 12;
  config.fb_count = 1;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  return config;
}

static esp_err_t streamHandler(httpd_req_t *request) {
  static const char *kType = "multipart/x-mixed-replace;boundary=frame";
  static const char *kBoundary = "\r\n--frame\r\n";
  esp_err_t result = httpd_resp_set_type(request, kType);
  if (result != ESP_OK) return result;

  while (true) {
    camera_fb_t *frame = esp_camera_fb_get();
    if (frame == nullptr) return ESP_FAIL;

    char header[80];
    int headerLength = snprintf(header, sizeof(header),
                                "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n",
                                static_cast<unsigned>(frame->len));
    result = httpd_resp_send_chunk(request, kBoundary, strlen(kBoundary));
    if (result == ESP_OK) result = httpd_resp_send_chunk(request, header, headerLength);
    if (result == ESP_OK)
      result = httpd_resp_send_chunk(request, reinterpret_cast<const char *>(frame->buf), frame->len);

    if (result == ESP_OK) {
      lastFrameBytes = frame->len;
      ++frameCount;
    }
    esp_camera_fb_return(frame);
    if (result != ESP_OK) break;
    vTaskDelay(pdMS_TO_TICKS(100));
  }
  return result;
}

static void sendStatus() {
  String json;
  json.reserve(180);
  json += "{\"external_down\":";
  json += externalButton.stableDown ? "true" : "false";
  json += ",\"external_presses\":";
  json += externalButton.pressCount;
  json += ",\"boot_down\":";
  json += bootButton.stableDown ? "true" : "false";
  json += ",\"boot_presses\":";
  json += bootButton.pressCount;
  json += ",\"frames\":";
  json += frameCount;
  json += ",\"frame_bytes\":";
  json += lastFrameBytes;
  json += "}";
  pageServer.sendHeader("Cache-Control", "no-store");
  pageServer.send(200, "application/json", json);
}

static void updateButton(ButtonState &state, bool rawDown, const char *label, uint32_t now) {
  if (rawDown != state.rawDown) {
    state.rawDown = rawDown;
    state.changedAt = now;
  }
  if (state.stableDown != state.rawDown && now - state.changedAt >= 30) {
    state.stableDown = state.rawDown;
    if (state.stableDown) ++state.pressCount;
    Serial.printf("CAMERA_DEBUG: %s %s\n", label,
                  state.stableDown ? "PRESSED" : "RELEASED");
  }
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  pinMode(kExternalButtonPin, INPUT_PULLUP);
  pinMode(kBootButtonPin, INPUT_PULLUP);
  pinMode(kUserLedPin, OUTPUT);
  digitalWrite(kUserLedPin, HIGH);

  if (!psramFound()) {
    Serial.println("CAMERA_DEBUG: PSRAM missing; select OPI PSRAM");
    return;
  }
  camera_config_t config = cameraConfig();
  esp_err_t result = esp_camera_init(&config);
  if (result != ESP_OK) {
    Serial.printf("CAMERA_DEBUG: camera init failed 0x%x\n", result);
    return;
  }
  cameraReady = true;
  Serial.printf("CAMERA_DEBUG: camera ready, sensor PID 0x%x\n", esp_camera_sensor_get()->id.PID);

  delay(1000);  // Allow camera startup current to settle before Wi-Fi.
  WiFi.mode(WIFI_AP);
  if (!WiFi.softAP(kApName)) {
    Serial.println("CAMERA_DEBUG: Wi-Fi AP failed");
    return;
  }

  pageServer.on("/", HTTP_GET, []() {
    pageServer.sendHeader("Cache-Control", "no-store");
    pageServer.send_P(200, "text/html; charset=utf-8", kPage);
  });
  pageServer.on("/status", HTTP_GET, sendStatus);
  pageServer.begin();

  httpd_config_t streamConfig = HTTPD_DEFAULT_CONFIG();
  streamConfig.server_port = 81;
  streamConfig.ctrl_port = 32769;
  streamConfig.stack_size = 8192;
  if (httpd_start(&streamServer, &streamConfig) != ESP_OK) {
    Serial.println("CAMERA_DEBUG: stream server failed");
    return;
  }
  httpd_uri_t streamUri = {};
  streamUri.uri = "/stream";
  streamUri.method = HTTP_GET;
  streamUri.handler = streamHandler;
  if (httpd_register_uri_handler(streamServer, &streamUri) != ESP_OK) {
    Serial.println("CAMERA_DEBUG: stream route failed");
    return;
  }
  webReady = true;
  Serial.printf("CAMERA_DEBUG: open http://%s/ on Wi-Fi %s\n",
                WiFi.softAPIP().toString().c_str(), kApName);
}

void loop() {
  uint32_t now = millis();
  updateButton(externalButton, digitalRead(kExternalButtonPin) == LOW, "D1", now);
  updateButton(bootButton, digitalRead(kBootButtonPin) == LOW, "onboard B", now);
  digitalWrite(kUserLedPin,
               (externalButton.stableDown || bootButton.stableDown) ? LOW : HIGH);
  if (cameraReady && webReady) pageServer.handleClient();
  delay(10);
}
