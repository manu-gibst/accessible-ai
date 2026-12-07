#include "esp_camera.h"
#include <WiFi.h>

// Seeed XIAO ESP32-S3 Sense camera pins. This test uses USB serial only.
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

static bool cameraReady = false;
static constexpr int kButtonPin = 2;  // XIAO D1; button connects this pin to GND.
static bool lastButtonDown = false;
static unsigned long lastCaptureMs = 0;

void setup() {
  Serial.begin(115200);
  delay(2000);
  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);  // The XIAO user LED is active LOW.
  Serial.println("CAMERA_TEST: button ready on D1; press to test");

  if (!psramFound()) {
    Serial.println("CAMERA_TEST: PSRAM missing; select OPI PSRAM in board settings");
    return;
  }

  camera_config_t config = cameraConfig();
  esp_err_t result = esp_camera_init(&config);
  if (result != ESP_OK) {
    Serial.printf("CAMERA_TEST: camera init failed, code 0x%x\n", result);
    return;
  }

  sensor_t *sensor = esp_camera_sensor_get();
  Serial.printf("CAMERA_TEST: camera initialized, sensor PID 0x%x\n", sensor->id.PID);
  cameraReady = true;

  // Allow the camera's startup current to settle before enabling Wi-Fi.
  delay(1000);
  WiFi.mode(WIFI_AP);
  if (WiFi.softAP("XIAO_Camera_Test")) {
    Serial.println("CAMERA_TEST: test Wi-Fi network started");
  } else {
    Serial.println("CAMERA_TEST: test Wi-Fi network failed");
  }
}

void loop() {
  bool buttonDown = digitalRead(kButtonPin) == LOW;
  digitalWrite(LED_BUILTIN, buttonDown ? LOW : HIGH);
  if (buttonDown != lastButtonDown) {
    Serial.println(buttonDown ? "CAMERA_TEST: BUTTON PRESSED"
                              : "CAMERA_TEST: BUTTON RELEASED");
    lastButtonDown = buttonDown;
  }

  if (!cameraReady) {
    delay(20);
    return;
  }

  if (lastCaptureMs == 0 || millis() - lastCaptureMs >= 5000) {
    lastCaptureMs = millis();
    camera_fb_t *frame = esp_camera_fb_get();
    if (frame == nullptr) {
      Serial.println("CAMERA_TEST: capture failed");
    } else {
      Serial.printf("CAMERA_TEST: JPEG captured, %u bytes, %ux%u\n",
                    static_cast<unsigned>(frame->len), frame->width, frame->height);
      esp_camera_fb_return(frame);
    }
  }
  delay(20);
}
