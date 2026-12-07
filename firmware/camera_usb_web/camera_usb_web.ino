#include "esp_camera.h"

// USB diagnostic protocol: PC sends 'S' (status) or 'F' (JPEG frame).
// Reply: "XAIF", one type byte, 32-bit little-endian length, then payload.
// No Wi-Fi or image upload is used in this sketch.
static constexpr int kButtonPin = 2;  // XIAO D1, pressed = LOW.
static constexpr int kBootPin = 0;    // Onboard B, pressed = LOW.
static constexpr int kLedPin = 21;    // Onboard LED, active LOW.
static constexpr int kCaptureLedPin = 4;  // XIAO D3 -> 330 ohm -> LED -> GND.
static constexpr uint32_t kCaptureLedMs = 1500;
static constexpr int kMotorPin = 1;  // XIAO D0 -> vibration module IN.
static constexpr uint32_t kMotorTestMs = 750;

struct Button {
  bool raw = false;
  bool down = false;
  uint32_t changedAt = 0;
  uint32_t presses = 0;
};
static Button externalButton;
static Button bootButton;
static bool cameraReady = false;
static bool captureLedActive = false;
static uint32_t captureLedOffAt = 0;

static void updateButton(Button &button, int pin, uint32_t now) {
  const bool raw = digitalRead(pin) == LOW;
  if (raw != button.raw) {
    button.raw = raw;
    button.changedAt = now;
  }
  if (button.down != button.raw && now - button.changedAt >= 30) {
    button.down = button.raw;
    if (button.down) {
      ++button.presses;
      if (pin == kButtonPin) {
        captureLedActive = true;
        captureLedOffAt = now + kCaptureLedMs;
      }
    }
  }
}

static void updateButtons() {
  const uint32_t now = millis();
  updateButton(externalButton, kButtonPin, now);
  updateButton(bootButton, kBootPin, now);
  digitalWrite(kLedPin, (externalButton.down || bootButton.down) ? LOW : HIGH);
  if (captureLedActive && static_cast<int32_t>(now - captureLedOffAt) >= 0)
    captureLedActive = false;
  digitalWrite(kCaptureLedPin, captureLedActive ? HIGH : LOW);
}

static void packet(char type, const uint8_t *payload, uint32_t length) {
  const uint8_t header[9] = {
    'X', 'A', 'I', 'F', static_cast<uint8_t>(type),
    static_cast<uint8_t>(length), static_cast<uint8_t>(length >> 8),
    static_cast<uint8_t>(length >> 16), static_cast<uint8_t>(length >> 24)
  };
  Serial.write(header, sizeof(header));
  if (length) Serial.write(payload, length);
}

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

void setup() {
  Serial.begin(115200);
  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(kBootPin, INPUT_PULLUP);
  pinMode(kLedPin, OUTPUT);
  digitalWrite(kLedPin, HIGH);
  pinMode(kCaptureLedPin, OUTPUT);
  digitalWrite(kCaptureLedPin, LOW);
  pinMode(kMotorPin, OUTPUT);
  digitalWrite(kMotorPin, LOW);
  if (!psramFound()) return;
  camera_config_t config = cameraConfig();
  cameraReady = esp_camera_init(&config) == ESP_OK;
}

void loop() {
  updateButtons();
  if (Serial.available()) {
    const char command = Serial.read();
    if (command == 'S') {
      char json[180];
      const int length = snprintf(json, sizeof(json),
        "{\"camera_ready\":%s,\"external_down\":%s,\"external_presses\":%lu,"
        "\"boot_down\":%s,\"boot_presses\":%lu}",
        cameraReady ? "true" : "false",
        externalButton.down ? "true" : "false",
        static_cast<unsigned long>(externalButton.presses),
        bootButton.down ? "true" : "false",
        static_cast<unsigned long>(bootButton.presses));
      packet('S', reinterpret_cast<const uint8_t *>(json), length);
    } else if (command == 'F' && cameraReady) {
      camera_fb_t *frame = esp_camera_fb_get();
      if (frame) {
        packet('F', frame->buf, frame->len);
        esp_camera_fb_return(frame);
      }
    } else if (command == 'V') {
      digitalWrite(kMotorPin, HIGH);
      delay(kMotorTestMs);
      digitalWrite(kMotorPin, LOW);
      packet('V', nullptr, 0);
    }
  }
  delay(5);
}
