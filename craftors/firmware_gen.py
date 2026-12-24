"""Firmware for synthesized products: ESP32 DevKitC, Arduino framework, built with PlatformIO.

The generator writes:
  include/config.h   pins and constants derived from the engineering plan (the only generated file)
  include/logic.h    the product behavior as pure, hardware-free C++ (item counting, watering, schedules)
  src/main.cpp       the Arduino application: reads sensors, calls logic.h, drives outputs and the display
  test/test_logic.cpp host tests of logic.h for this product's configuration
  platformio.ini     the ESP32 target and library dependencies

Verification that runs here, reported separately and honestly:
  FW_LOGIC_TESTS   test_logic.cpp compiled with the host C++ compiler and run. Proves the behavior logic.
  FW_SOURCE_CHECK  main.cpp compiled with -fsyntax-only against minimal API stubs in host_stubs/. Proves the
                   application is well-formed C++ against the subset of the Arduino and library APIs it uses, as
                   the stubs declare them. It does not prove the real library headers match.
  FW_TARGET_BUILD  `pio run` for the ESP32 target when PlatformIO is installed; otherwise UNKNOWN.
"""
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from .system import synthesize

GPIO = re.compile(r"gpio(\d+)")

LOGIC = r"""#pragma once
// Product behavior without hardware access, so it can be tested on any computer.
#include <stdint.h>
#include <stdio.h>

namespace craftors {

// Accepts one event per channel, ignoring repeats closer than min_gap_ms (contact bounce or an item wobbling
// in the beam). Unsigned subtraction keeps the comparison correct when millis() wraps.
struct PulseFilter {
  uint32_t min_gap_ms = 80;
  uint32_t last_ms = 0;
  bool seen = false;
  bool accept(uint32_t now_ms) {
    if (seen && (uint32_t)(now_ms - last_ms) < min_gap_ms) return false;
    last_ms = now_ms;
    seen = true;
    return true;
  }
};

// Counts items per slot. Each slot has a value in the smallest unit of the product's value display (0 when the
// product counts without a value).
template <int N>
struct ItemCounter {
  uint32_t values[N];
  uint32_t counts[N];
  PulseFilter filters[N];
  void init(const uint32_t* slot_values, uint32_t min_gap_ms) {
    for (int i = 0; i < N; ++i) { values[i] = slot_values[i]; counts[i] = 0; filters[i].min_gap_ms = min_gap_ms; }
  }
  // Called once per beam break. Returns true when the event counts as an item.
  bool beam_broken(int slot, uint32_t now_ms) {
    if (slot < 0 || slot >= N || !filters[slot].accept(now_ms)) return false;
    counts[slot] += 1;
    return true;
  }
  uint64_t total_value() const {
    uint64_t total = 0;
    for (int i = 0; i < N; ++i) total += (uint64_t)values[i] * counts[i];
    return total;
  }
  uint64_t total_items() const {
    uint64_t total = 0;
    for (int i = 0; i < N; ++i) total += counts[i];
    return total;
  }
  void reset() { for (int i = 0; i < N; ++i) counts[i] = 0; }
};

// Formats a value held in its smallest unit: decimals 2 and prefix "$" print 1234 as $12.34.
inline int format_value(uint64_t value, int decimals, const char* prefix, char* out, int size) {
  if (decimals <= 0) return snprintf(out, size, "%s%llu", prefix, (unsigned long long)value);
  uint64_t scale = 1;
  for (int i = 0; i < decimals; ++i) scale *= 10;
  return snprintf(out, size, "%s%llu.%0*llu", prefix, (unsigned long long)(value / scale), decimals,
                  (unsigned long long)(value % scale));
}

// Water when the reading falls below dry, for at most max_run_ms, then wait min_gap_ms so the water can soak in.
struct WateringController {
  float dry = 500;
  float wet_margin = 100;
  uint32_t max_run_ms = 5000;
  uint32_t min_gap_ms = 600000;
  bool running = false;
  bool watered = false;
  uint32_t started_ms = 0;
  uint32_t stopped_ms = 0;
  bool update(float reading, uint32_t now_ms) {
    if (running) {
      if ((uint32_t)(now_ms - started_ms) >= max_run_ms || reading >= dry + wet_margin) {
        running = false;
        stopped_ms = now_ms;
        watered = true;
      }
      return running;
    }
    bool rested = !watered || (uint32_t)(now_ms - stopped_ms) >= min_gap_ms;
    if (reading < dry && rested) {
      running = true;
      started_ms = now_ms;
    }
    return running;
  }
};

struct IntervalTimer {
  uint32_t period_ms = 1000;
  uint32_t last_ms = 0;
  bool started = false;
  bool due(uint32_t now_ms) {
    if (!started) { started = true; last_ms = now_ms; return false; }
    if ((uint32_t)(now_ms - last_ms) < period_ms) return false;
    last_ms += period_ms;
    return true;
  }
};

// Raises at high and clears below high - hysteresis, so a reading near the limit does not flicker.
struct ThresholdAlert {
  float high = 30;
  float hysteresis = 0.5f;
  bool active = false;
  bool update(float value) {
    if (!active && value > high) active = true;
    else if (active && value < high - hysteresis) active = false;
    return active;
  }
};

}  // namespace craftors
"""

MAIN = r"""// Generated by Craftors from the product's engineering specification. Pins and constants: include/config.h.
#include <Arduino.h>
#include <Wire.h>
#include <Preferences.h>
#include <WiFi.h>
#include "config.h"
#include "logic.h"
#if HAS_DISPLAY
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
Adafruit_SSD1306 screen(128, 64, &Wire, -1);
#endif
#if HAS_TEMPERATURE
#include <Adafruit_BME280.h>
Adafruit_BME280 climate;
craftors::IntervalTimer climate_timer;
craftors::ThresholdAlert heat_alert;
float last_temperature = NAN, last_humidity = NAN;
#endif
#if HAS_SOIL
#include <Adafruit_seesaw.h>
Adafruit_seesaw soil;
craftors::IntervalTimer soil_timer;
float last_moisture = NAN;
#endif
#if HAS_PUMP
craftors::WateringController watering;
#endif
#if HAS_SERVO
#include <ESP32Servo.h>
Servo gate;
craftors::IntervalTimer feed_timer;
uint32_t gate_opened_ms = 0;
bool gate_open = false;
#endif

Preferences storage;
bool redraw = true;

#if ITEM_COUNT > 0
craftors::ItemCounter<ITEM_COUNT> items;
volatile uint32_t pending[6];
volatile uint32_t pending_ms[6];

// One interrupt per slot on the edge where the beam becomes broken. The handler only records the time;
// the filter and the total run in loop().
#define BEAM_HANDLER(n) void IRAM_ATTR on_beam_##n() { pending[n] = pending[n] + 1; pending_ms[n] = millis(); }
BEAM_HANDLER(0) BEAM_HANDLER(1) BEAM_HANDLER(2) BEAM_HANDLER(3) BEAM_HANDLER(4) BEAM_HANDLER(5)
typedef void (*Handler)();
Handler handlers[6] = {on_beam_0, on_beam_1, on_beam_2, on_beam_3, on_beam_4, on_beam_5};

void save_counts() {
  for (int i = 0; i < ITEM_COUNT; ++i) {
    char key[8];
    snprintf(key, sizeof key, "c%d", i);
    storage.putUInt(key, items.counts[i]);
  }
}

// The headline figure: the total value when slots have values, otherwise the number of items.
void headline(char* out, int size) {
#if HAS_VALUE
  craftors::format_value(items.total_value(), VALUE_DECIMALS, VALUE_PREFIX, out, size);
#else
  snprintf(out, size, "%llu", (unsigned long long)items.total_items());
#endif
}

void report_total(int slot) {
  char total[24];
  headline(total, sizeof total);
  Serial.printf("{\"slot\":%d,\"item\":\"%s\",\"items\":%llu,\"value\":%llu,\"total\":\"%s\"}\n", slot + 1,
                slot >= 0 ? ITEM_NAMES[slot] : "", (unsigned long long)items.total_items(),
                (unsigned long long)items.total_value(), total);
}
#endif

#if BUTTON_COUNT > 0
craftors::PulseFilter button_filters[BUTTON_COUNT];
bool button_down[BUTTON_COUNT];
#endif

void draw() {
#if HAS_DISPLAY
  screen.clearDisplay();
  screen.setTextColor(SSD1306_WHITE);
  screen.setTextSize(1);
  screen.setCursor(0, 0);
  screen.println(PRODUCT_TITLE);
#if ITEM_COUNT > 0
  char total[24];
  headline(total, sizeof total);
  screen.setTextSize(2);
  screen.setCursor(0, 16);
  screen.println(total);
  screen.setTextSize(1);
  for (int i = 0; i < ITEM_COUNT; ++i) {
    screen.setCursor((i % 3) * 43, 40 + (i / 3) * 12);
    screen.print(ITEM_SHORT[i]);
    screen.print(":");
    screen.print((unsigned long)items.counts[i]);
  }
#endif
#if HAS_TEMPERATURE
  screen.setTextSize(2);
  screen.setCursor(0, 16);
  screen.print(last_temperature, 1);
  screen.println(" C");
  screen.setTextSize(1);
  screen.print(last_humidity, 0);
  screen.println(" %RH");
  if (heat_alert.active) screen.println("HIGH TEMPERATURE");
#endif
#if HAS_SOIL
  screen.setTextSize(1);
  screen.print("Soil: ");
  screen.println(last_moisture, 0);
#endif
#if HAS_PUMP
  screen.println(watering.running ? "Watering" : "Idle");
#endif
#if HAS_SERVO
  screen.println(gate_open ? "Feeding" : "Next feed scheduled");
#endif
  screen.display();
#endif
}

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_OFF);  // The power budget assumes the radio stays off.
  btStop();
  storage.begin("craftors", false);
  Wire.begin(I2C_SDA, I2C_SCL);
#if HAS_DISPLAY
  if (!screen.begin(SSD1306_SWITCHCAPVCC, OLED_ADDRESS)) Serial.println("{\"error\":\"display not found\"}");
#endif
#if ITEM_COUNT > 0
  items.init(ITEM_VALUES, ITEM_MIN_GAP_MS);
  for (int i = 0; i < ITEM_COUNT; ++i) {
    char key[8];
    snprintf(key, sizeof key, "c%d", i);
    items.counts[i] = storage.getUInt(key, 0);
    pending[i] = 0;
    pinMode(ITEM_PINS[i], INPUT_PULLUP);  // Open-collector receiver: the pull-up makes an intact beam read HIGH.
    attachInterrupt(digitalPinToInterrupt(ITEM_PINS[i]), handlers[i], BEAM_BROKEN_EDGE);
  }
#endif
#if HAS_TEMPERATURE
  if (!climate.begin(BME280_ADDRESS, &Wire)) Serial.println("{\"error\":\"BME280 not found\"}");
  climate_timer.period_ms = TEMPERATURE_INTERVAL_MS;
  heat_alert.high = TEMPERATURE_ALERT_C;
#endif
#if HAS_SOIL
  if (!soil.begin(SOIL_ADDRESS)) Serial.println("{\"error\":\"soil sensor not found\"}");
  soil_timer.period_ms = SOIL_INTERVAL_MS;
#endif
#if HAS_PUMP
  pinMode(PUMP_PIN, OUTPUT);
  digitalWrite(PUMP_PIN, LOW);
  watering.dry = SOIL_DRY;
  watering.max_run_ms = PUMP_RUN_MS;
  watering.min_gap_ms = PUMP_MIN_GAP_MS;
#endif
#if HAS_SERVO
  gate.attach(SERVO_PIN);
  gate.write(GATE_CLOSED_DEG);
  feed_timer.period_ms = FEED_INTERVAL_MS;
#endif
#if BUTTON_COUNT > 0
  for (int i = 0; i < BUTTON_COUNT; ++i) {
    pinMode(BUTTON_PINS[i], INPUT_PULLUP);
    button_filters[i].min_gap_ms = 250;
    button_down[i] = false;
  }
#endif
  draw();
}

void handle_command(const char* line) {
#if ITEM_COUNT > 0
  if (strcmp(line, "reset") == 0) {
    items.reset();
    save_counts();
    report_total(-1);
    redraw = true;
  } else if (strcmp(line, "total") == 0) {
    report_total(-1);
  }
#endif
#if HAS_SERVO
  if (strcmp(line, "feed") == 0) { gate.write(GATE_OPEN_DEG); gate_open = true; gate_opened_ms = millis(); }
#endif
}

void loop() {
  uint32_t now = millis();
#if ITEM_COUNT > 0
  for (int i = 0; i < ITEM_COUNT; ++i) {
    noInterrupts();
    uint32_t events = pending[i];
    uint32_t at = pending_ms[i];
    pending[i] = 0;
    interrupts();
    if (events && items.beam_broken(i, at)) {
      save_counts();
      report_total(i);
      redraw = true;
    }
  }
#endif
#if HAS_TEMPERATURE
  if (climate_timer.due(now)) {
    last_temperature = climate.readTemperature();
    last_humidity = climate.readHumidity();
    heat_alert.update(last_temperature);
    Serial.printf("{\"temperature_c\":%.2f,\"humidity\":%.1f,\"alert\":%s}\n", last_temperature, last_humidity,
                  heat_alert.active ? "true" : "false");
    redraw = true;
  }
#endif
#if HAS_SOIL
  if (soil_timer.due(now)) {
    last_moisture = soil.touchRead(0);
    Serial.printf("{\"moisture\":%.0f}\n", last_moisture);
    redraw = true;
  }
#endif
#if HAS_PUMP
  bool pump = watering.update(isnan(last_moisture) ? SOIL_DRY + 1000 : last_moisture, now);
  if (pump != (digitalRead(PUMP_PIN) == HIGH)) { digitalWrite(PUMP_PIN, pump ? HIGH : LOW); redraw = true; }
#endif
#if HAS_SERVO
  if (feed_timer.due(now) && !gate_open) { gate.write(GATE_OPEN_DEG); gate_open = true; gate_opened_ms = now; redraw = true; }
  if (gate_open && (uint32_t)(now - gate_opened_ms) >= GATE_OPEN_MS) { gate.write(GATE_CLOSED_DEG); gate_open = false; redraw = true; }
#endif
#if BUTTON_COUNT > 0
  for (int i = 0; i < BUTTON_COUNT; ++i) {
    bool down = digitalRead(BUTTON_PINS[i]) == LOW;
    if (down && !button_down[i] && button_filters[i].accept(now)) handle_command(BUTTON_ACTIONS[i]);
    button_down[i] = down;
  }
#endif
  static char line[32];
  static int length = 0;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') { line[length] = 0; if (length) handle_command(line); length = 0; }
    else if (length < (int)sizeof line - 1) line[length++] = c;
  }
  if (redraw) { draw(); redraw = false; }
}
"""

STUBS = {
    "Arduino.h": r"""#pragma once
// Minimal declarations of the Arduino-ESP32 API used by main.cpp, for a host syntax check only.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#define IRAM_ATTR
#define INPUT 0x01
#define OUTPUT 0x03
#define INPUT_PULLUP 0x05
#define LOW 0x0
#define HIGH 0x1
#define RISING 0x01
#define FALLING 0x02
#define CHANGE 0x03
uint32_t millis();
void pinMode(uint8_t pin, uint8_t mode);
int digitalRead(uint8_t pin);
void digitalWrite(uint8_t pin, uint8_t value);
int digitalPinToInterrupt(uint8_t pin);
void attachInterrupt(uint8_t pin, void (*handler)(void), int mode);
void noInterrupts();
void interrupts();
struct HardwareSerial {
  void begin(unsigned long baud);
  int available();
  int read();
  size_t println(const char* text);
  size_t printf(const char* format, ...);
};
extern HardwareSerial Serial;
""",
    "Wire.h": "#pragma once\n#include <Arduino.h>\nstruct TwoWire { bool begin(int sda, int scl); };\nextern TwoWire Wire;\n",
    "Preferences.h": "#pragma once\n#include <Arduino.h>\nstruct Preferences { bool begin(const char* name, bool read_only); "
                     "uint32_t getUInt(const char* key, uint32_t fallback); size_t putUInt(const char* key, uint32_t value); };\n",
    "Adafruit_GFX.h": "#pragma once\n#include <Arduino.h>\n",
    "WiFi.h": "#pragma once\n#include <Arduino.h>\n#define WIFI_OFF 0\nstruct WiFiClass { bool mode(int m); };\n"
              "extern WiFiClass WiFi;\nbool btStop();\n",
    "Adafruit_SSD1306.h": r"""#pragma once
#include <Wire.h>
#define SSD1306_SWITCHCAPVCC 0x02
#define SSD1306_WHITE 1
struct Adafruit_SSD1306 {
  Adafruit_SSD1306(uint8_t w, uint8_t h, TwoWire* wire, int8_t reset);
  bool begin(uint8_t vcc, uint8_t address);
  void clearDisplay();
  void display();
  void setTextSize(uint8_t size);
  void setTextColor(uint16_t color);
  void setCursor(int16_t x, int16_t y);
  size_t print(const char* text);
  size_t print(unsigned long value);
  size_t print(float value, int digits);
  size_t println(const char* text);
  size_t println(float value, int digits);
};
""",
    "Adafruit_BME280.h": "#pragma once\n#include <Wire.h>\nstruct Adafruit_BME280 { bool begin(uint8_t address, TwoWire* wire); "
                         "float readTemperature(); float readHumidity(); };\n",
    "Adafruit_seesaw.h": "#pragma once\n#include <Arduino.h>\nstruct Adafruit_seesaw { bool begin(uint8_t address); "
                         "uint16_t touchRead(uint8_t pin); };\n",
    "ESP32Servo.h": "#pragma once\n#include <Arduino.h>\nstruct Servo { int attach(int pin); void write(int angle); };\n",
}

PLATFORMIO = """; ESP32 DevKitC (ESP32-WROOM-32E), Arduino framework.
[env:esp32dev]
platform = espressif32 @ 9.0.0
board = esp32dev
framework = arduino
monitor_speed = 115200
build_flags = -Iinclude
lib_deps =
{deps}
"""


def c_string(text):
    """A C string literal for text from the specification (names are validated to a safe character set)."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def number(pin):
    return int(GPIO.fullmatch(pin)[1])


def config(plan):
    fw = plan["firmware"]
    items = fw["items"]
    lines = ["#pragma once", "// Generated from the engineering specification. Do not edit: change the specification.",
             "#include <stdint.h>", '#define PRODUCT_TITLE "' + re.sub(r'[^A-Za-z0-9 .,:()-]', '', plan["name"])[:21] + '"',
             f"#define I2C_SDA {number('gpio21')}", f"#define I2C_SCL {number('gpio22')}",
             f"#define HAS_DISPLAY {int(fw['display'])}", "#define OLED_ADDRESS 0x3C",
             f"#define ITEM_COUNT {len(items)}"]
    if items:
        value = fw["value_format"] or {"prefix": "", "decimals": 0}
        lines += [
            "// Adafruit 2167 receiver output is LOW while the beam is broken (open collector with pull-up).",
            "#define BEAM_BROKEN_EDGE FALLING",
            "#define ITEM_MIN_GAP_MS 80",
            f"#define HAS_VALUE {int(any(item['value'] for item in items))}",
            f"#define VALUE_PREFIX {c_string(value['prefix'])}",
            f"#define VALUE_DECIMALS {value['decimals']}",
            f"static const uint8_t ITEM_PINS[ITEM_COUNT] = {{{', '.join(str(number(i['pin'])) for i in items)}}};",
            f"static const uint32_t ITEM_VALUES[ITEM_COUNT] = {{{', '.join(str(i['value']) for i in items)}}};",
            "static const char* const ITEM_NAMES[ITEM_COUNT] = {" + ", ".join(c_string(i["name"]) for i in items) + "};",
            "static const char* const ITEM_SHORT[ITEM_COUNT] = {" + ", ".join(c_string(i["name"][:4]) for i in items) + "};",
        ]
    temperature = fw["temperature"]
    lines.append(f"#define HAS_TEMPERATURE {int(bool(temperature))}")
    if temperature:
        lines += ["#define BME280_ADDRESS 0x77", f"#define TEMPERATURE_INTERVAL_MS {temperature['interval_s'] * 1000}UL",
                  f"#define TEMPERATURE_ALERT_C {float(temperature['alert_c'] if temperature['alert_c'] is not None else 30.0)}f"]
    soil = fw["soil"]
    lines.append(f"#define HAS_SOIL {int(bool(soil))}")
    if soil:
        lines += ["#define SOIL_ADDRESS 0x36", f"#define SOIL_INTERVAL_MS {soil['interval_s'] * 1000}UL",
                  f"#define SOIL_DRY {float(soil['dry'])}f"]
    pump = fw["pump"]
    lines.append(f"#define HAS_PUMP {int(bool(pump))}")
    if pump:
        lines += [f"#define PUMP_PIN {number(pump['pin'])}", f"#define PUMP_RUN_MS {pump['run_s'] * 1000}UL",
                  f"#define PUMP_MIN_GAP_MS {pump['min_gap_s'] * 1000}UL"]
    servo = fw["servo"]
    lines.append(f"#define HAS_SERVO {int(bool(servo))}")
    if servo:
        lines += [f"#define SERVO_PIN {number(servo['pin'])}", f"#define FEED_INTERVAL_MS {servo['interval_s'] * 1000}UL",
                  f"#define GATE_OPEN_MS {servo['open_ms']}UL", "#define GATE_CLOSED_DEG 0", "#define GATE_OPEN_DEG 90"]
    buttons = fw["buttons"]
    lines.append(f"#define BUTTON_COUNT {len(buttons)}")
    if buttons:
        action = {"manual_feed": "feed", "reset_total": "reset", "general": "total"}
        lines.append(f"static const uint8_t BUTTON_PINS[BUTTON_COUNT] = {{{', '.join(str(number(b['pin'])) for b in buttons)}}};")
        lines.append("static const char* const BUTTON_ACTIONS[BUTTON_COUNT] = {" +
                     ", ".join(f'"{action[b["purpose"]]}"' for b in buttons) + "};")
    return "\n".join(lines) + "\n"


def tests(plan):
    """Host tests for this product's configuration of logic.h."""
    fw = plan["firmware"]
    body = ['#include "config.h"', '#include "logic.h"', "#include <assert.h>", "#include <string.h>",
            "using namespace craftors;", "static int checks = 0;", "#define CHECK(x) do { assert(x); ++checks; } while (0)",
            "int main() {",
            "  char text[24];",
            "  format_value(0, 2, \"$\", text, sizeof text); CHECK(strcmp(text, \"$0.00\") == 0);",
            "  format_value(1234, 2, \"$\", text, sizeof text); CHECK(strcmp(text, \"$12.34\") == 0);",
            "  format_value(100005, 2, \"\", text, sizeof text); CHECK(strcmp(text, \"1000.05\") == 0);",
            "  format_value(7, 0, \"\", text, sizeof text); CHECK(strcmp(text, \"7\") == 0);",
            "  format_value(1005, 3, \"\", text, sizeof text); CHECK(strcmp(text, \"1.005\") == 0);"]
    if fw["items"]:
        body += [
            "  ItemCounter<ITEM_COUNT> c; c.init(ITEM_VALUES, ITEM_MIN_GAP_MS);",
            "  uint64_t expected = 0; uint32_t t = 1000;",
            "  for (int i = 0; i < ITEM_COUNT; ++i) { CHECK(c.beam_broken(i, t)); expected += ITEM_VALUES[i]; t += 10; }",
            "  CHECK(c.total_value() == expected && c.total_items() == ITEM_COUNT);  // One item in each slot.",
            "  CHECK(!c.beam_broken(0, t - 10 * ITEM_COUNT + 5));  // A bounce inside the gap is ignored.",
            "  CHECK(c.beam_broken(0, 1000 + ITEM_MIN_GAP_MS)); expected += ITEM_VALUES[0];",
            "  CHECK(c.total_value() == expected);  // A second item after the gap counts.",
            "  CHECK(!c.beam_broken(-1, t) && !c.beam_broken(ITEM_COUNT, t));  // Unknown slots are rejected.",
            "  ItemCounter<ITEM_COUNT> w; w.init(ITEM_VALUES, ITEM_MIN_GAP_MS);",
            "  CHECK(w.beam_broken(0, 0xFFFFFFF0u)); CHECK(!w.beam_broken(0, 0x10u)); CHECK(w.beam_broken(0, 0x100u));",
            "  c.reset(); CHECK(c.total_value() == 0 && c.total_items() == 0);",
            "  for (int n = 0; n < 1000; ++n) c.beam_broken(ITEM_COUNT - 1, 5000 + n * ITEM_MIN_GAP_MS);",
            "  CHECK(c.total_value() == 1000ull * ITEM_VALUES[ITEM_COUNT - 1]);  // 1000 items in one slot.",
            "  CHECK(c.total_items() == 1000);",
        ]
    if fw["temperature"]:
        body += ["  ThresholdAlert a; a.high = TEMPERATURE_ALERT_C;",
                 "  CHECK(!a.update(TEMPERATURE_ALERT_C - 1)); CHECK(a.update(TEMPERATURE_ALERT_C + 0.1f));",
                 "  CHECK(a.update(TEMPERATURE_ALERT_C - 0.2f)); CHECK(!a.update(TEMPERATURE_ALERT_C - 1));",
                 "  IntervalTimer s; s.period_ms = TEMPERATURE_INTERVAL_MS; CHECK(!s.due(0));",
                 "  CHECK(!s.due(TEMPERATURE_INTERVAL_MS - 1)); CHECK(s.due(TEMPERATURE_INTERVAL_MS));"]
    if fw["pump"]:
        body += ["  WateringController p; p.dry = SOIL_DRY; p.max_run_ms = PUMP_RUN_MS; p.min_gap_ms = PUMP_MIN_GAP_MS;",
                 "  CHECK(!p.update(SOIL_DRY + 50, 0));  // Moist soil: no water.",
                 "  CHECK(p.update(SOIL_DRY - 50, 10));  // Dry soil starts the pump.",
                 "  CHECK(p.update(SOIL_DRY - 50, 10 + PUMP_RUN_MS - 1));",
                 "  CHECK(!p.update(SOIL_DRY - 50, 10 + PUMP_RUN_MS));  // The run limit stops it.",
                 "  CHECK(!p.update(SOIL_DRY - 50, 10 + PUMP_RUN_MS + PUMP_MIN_GAP_MS - 1));  // Soak time.",
                 "  CHECK(p.update(SOIL_DRY - 50, 10 + PUMP_RUN_MS + PUMP_MIN_GAP_MS));  // Then it may water again.",
                 "  CHECK(!p.update(SOIL_DRY + 200, 20 + PUMP_RUN_MS + PUMP_MIN_GAP_MS));  // Wet soil stops it early."]
    if fw["servo"]:
        body += ["  IntervalTimer f; f.period_ms = FEED_INTERVAL_MS; CHECK(!f.due(0));",
                 "  int feeds = 0; for (uint32_t m = 0; m <= 3 * FEED_INTERVAL_MS; m += 1000) feeds += f.due(m);",
                 "  CHECK(feeds == 3);  // One feed per period."]
    body += ['  printf("%d checks passed\\n", checks);', "  return 0;", "}"]
    return "\n".join(body) + "\n"


def deps(plan):
    fw = plan["firmware"]
    names = []
    if fw["display"]:
        names += ["adafruit/Adafruit SSD1306 @ 2.5.18", "adafruit/Adafruit GFX Library @ 2.0.0"]
    if fw["temperature"]:
        names += ["adafruit/Adafruit BME280 Library @ 2.3.0", "adafruit/Adafruit Unified Sensor @ 1.1.15"]
    if fw["soil"]:
        names.append("adafruit/Adafruit seesaw Library @ 1.7.10")
    if fw["servo"]:
        names.append("madhephaestus/ESP32Servo @ 6.0.0")
    return "\n".join(f"  {name}" for name in names) or "  ; none"


def readme(plan):
    rows = "\n".join(f"| {row['net']} | GPIO{number(row['controller_pin'])} | {row['part']}.{row['pin']} | {row['mode']} |"
                     for row in plan["pins"] if row["mode"] != "i2c")
    return f"""# Firmware: {plan['name']}

Target: Espressif ESP32-DevKitC (ESP32-WROOM-32E), Arduino framework, PlatformIO.

## Build and flash

1. Install PlatformIO Core (`pip install platformio`).
2. Connect the board over Micro-USB.
3. Run `pio run -t upload` in this folder, then `pio device monitor` to read the JSON lines at 115200 baud.

The platform (espressif32 9.0.0) and library versions are pinned in platformio.ini; these are the versions the
build server compiled. `firmware.bin`, when present, is that build's application image (flash it at 0x10000, or
let `pio run -t upload` build and flash everything).

## Pins (from the engineering specification)

| Net | GPIO | Part pin | Mode |
|---|---|---|---|
{rows}

I2C: SDA GPIO21, SCL GPIO22. Devices: {', '.join(f"{part} at {address}" for address, part in plan['i2c'].items()) or 'none'}.

## Serial commands

Send a line ending in a newline: `total` prints the total, `reset` clears it after the box is emptied
(products with item slots), `feed` opens the gate once (feeders). Every event prints one JSON line.

## What was verified

See `build-report.json`. Host tests prove the logic in `include/logic.h`. The ESP32 build and behavior on
hardware are verified only when `pio run` and the bench tests are run.
"""


# Build tools, compiled tests and PlatformIO (which runs library build scripts) see only what they need to run.
# Provider keys, payment and database credentials stay in the worker.
BUILD_ENV = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
             "LD_LIBRARY_PATH", "LANG", "LC_ALL", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA",
             "LOCALAPPDATA", "PYTHONUSERBASE", "PLATFORMIO_CORE_DIR"}


def build_env(**extra):
    env = {key: value for key, value in os.environ.items() if key.upper() in BUILD_ENV}
    env.update(extra)
    return env


def run(args, cwd, timeout=120):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout,
                          env=build_env())


def platformio():
    """The PlatformIO command: its launcher, or the installed Python module (some hosts block the launcher)."""
    found = shutil.which("pio") or shutil.which("platformio")
    if found:
        return [found]
    if importlib.util.find_spec("platformio"):
        return [sys.executable, "-m", "platformio"]
    return None


SIZE = re.compile(r"^(RAM|Flash):.*?used (\d+) bytes from (\d+) bytes", re.M)


def target_build(pio, folder, log):
    """Build the ESP32 image. Compiled framework objects are shared through a build cache, so only the first build on
    a server compiles the Arduino core. The image is kept as firmware.bin; PlatformIO's work folder is removed."""
    env = build_env(PLATFORMIO_BUILD_CACHE_DIR=str(Path(os.environ.get(
        "CRAFTORS_PIO_CACHE", Path.home() / ".platformio" / "craftors-build-cache"))))
    try:
        target = subprocess.run([*pio, "run"], cwd=folder, capture_output=True, text=True, errors="replace",
                                timeout=int(os.environ.get("CRAFTORS_TARGET_BUILD_TIMEOUT", "900")), env=env)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"code": "FW_TARGET_BUILD", "status": "UNKNOWN", "message": f"PlatformIO did not finish: {error}."}
    log.append(target.stdout[-20000:] + target.stderr[-5000:])
    work = folder / ".pio"
    image = work / "build" / "esp32dev" / "firmware.bin"
    passed = target.returncode == 0 and image.exists()
    if passed:
        shutil.copyfile(image, folder / "firmware.bin")
    shutil.rmtree(work, ignore_errors=True)
    usage = {name.lower(): (int(used), int(total)) for name, used, total in SIZE.findall(target.stdout)}
    detail = "; ".join(f"{name} {used} of {total} bytes ({100 * used / total:.1f}%)"
                       for name, (used, total) in usage.items())
    return {"code": "FW_TARGET_BUILD", "status": "PASS" if passed else "FAIL",
            "message": (f"PlatformIO built the ESP32 image firmware/firmware.bin. {detail}." if passed else
                        "PlatformIO could not build the ESP32 firmware; see firmware/build.log."),
            "artifact": "firmware/build.log", "actual": usage.get("flash", (None,))[0],
            "expected": usage.get("flash", (None, None))[1],
            "evidence": "pio run for board esp32dev, Arduino framework, with the libraries in platformio.ini."}


def compiler():
    return shutil.which("g++") or shutil.which("clang++")


def logic_tests(cxx, folder, log):
    """Compile and run test_logic.cpp. An operating-system refusal to run the binary is UNKNOWN, not a failure."""
    binary = folder / ".test_logic.exe"
    try:
        made = run([cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-Iinclude", "test/test_logic.cpp",
                    "-o", str(binary)], folder)
        log.append(made.stdout + made.stderr)
        if made.returncode:
            return {"code": "FW_LOGIC_TESTS", "status": "FAIL", "artifact": "firmware/build.log",
                    "message": "The host logic tests do not compile."}
        for attempt in range(2):
            try:
                ran = run([str(binary)], folder, 60)
                break
            except OSError as error:
                if attempt:
                    return {"code": "FW_LOGIC_TESTS", "status": "UNKNOWN",
                            "message": f"The host refused to run the compiled test binary ({error.strerror or error})."}
        log.append(ran.stdout + ran.stderr)
        found = re.search(r"(\d+) checks passed", ran.stdout)
        passed = ran.returncode == 0 and found
        return {"code": "FW_LOGIC_TESTS", "status": "PASS" if passed else "FAIL", "artifact": "firmware/build.log",
                "actual": int(found.group(1)) if passed else 0,
                "message": f"{found.group(1)} host checks of the product logic passed." if passed else
                           "A host logic test failed. See firmware/build.log."}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"code": "FW_LOGIC_TESTS", "status": "UNKNOWN", "message": f"The compiler did not run: {error}."}
    finally:
        binary.unlink(missing_ok=True)


def pin_agreement(text, spec, plan):
    """Compare the GPIOs compiled into config.h with the wiring in the design graph, part by part."""
    def values(name):
        match = re.search(rf"{name}\[[A-Z_]+\] = \{{([^}}]*)\}}", text) or re.search(rf"#define {name} (\d+)", text)
        return [int(v) for v in re.findall(r"\d+", match.group(1))] if match else []
    firmware = {}
    for item, pin in zip(plan["firmware"]["items"], values("ITEM_PINS")):
        firmware[f"beam-rx-{item['key']}"] = pin
    for index, pin in enumerate(values("BUTTON_PINS"), 1):
        firmware[f"button-{index}"] = pin
    for name, part in (("PUMP_PIN", "pump-driver"), ("SERVO_PIN", "servo")):
        if values(name):
            firmware[part] = values(name)[0]
    wired = {}
    for wire in spec.graph.connections:
        if wire.component_a == "controller" and GPIO.fullmatch(wire.pin_a) and wire.pin_b not in {"sda", "scl"}:
            wired[wire.component_b] = number(wire.pin_a)
    i2c = {(wire.component_b, wire.pin_b): wire.pin_a for wire in spec.graph.connections
           if wire.component_a == "controller" and wire.pin_b in {"sda", "scl"}}
    bus_ok = all(pin == ("gpio21" if key[1] == "sda" else "gpio22") for key, pin in i2c.items()) and \
        values("I2C_SDA") == [21] and values("I2C_SCL") == [22]
    mismatched = sorted(part for part in set(firmware) | set(wired) if firmware.get(part) != wired.get(part))
    ok = not mismatched and bus_ok
    return {"code": "FW_PIN_AGREEMENT", "status": "PASS" if ok else "FAIL",
            "message": (f"The firmware's {len(firmware)} signal pins and the I2C bus match the design wiring."
                        if ok else "Firmware pins differ from the design wiring for: " +
                        ", ".join(f"{part} (firmware {firmware.get(part)}, wiring {wired.get(part)})"
                                  for part in mismatched) + ("" if bus_ok else "; the I2C pins differ") + "."),
            "artifact": "firmware/include/config.h", "actual": firmware, "expected": wired}


def build(spec, folder):
    """Write the firmware project and verify it. Returns (summary, checks)."""
    plan = synthesize(spec.engineering.system)
    for sub in ("include", "src", "test", "host_stubs"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "include" / "config.h").write_text(config(plan), encoding="utf-8")
    (folder / "include" / "logic.h").write_text(LOGIC, encoding="utf-8")
    (folder / "src" / "main.cpp").write_text(MAIN, encoding="utf-8")
    (folder / "test" / "test_logic.cpp").write_text(tests(plan), encoding="utf-8")
    for name, text in STUBS.items():
        (folder / "host_stubs" / name).write_text(text, encoding="utf-8")
    (folder / "platformio.ini").write_text(PLATFORMIO.format(deps=deps(plan)), encoding="utf-8")
    (folder / "README.md").write_text(readme(plan), encoding="utf-8")
    checks, log = [pin_agreement((folder / "include" / "config.h").read_text(encoding="utf-8"), spec, plan)], []
    cxx = compiler()
    if not cxx:
        checks.append({"code": "FW_LOGIC_TESTS", "status": "UNKNOWN", "message": "No host C++ compiler is installed."})
        checks.append({"code": "FW_SOURCE_CHECK", "status": "UNKNOWN", "message": "No host C++ compiler is installed."})
    else:
        checks.append(logic_tests(cxx, folder, log))
        try:
            syntax = run([cxx, "-std=c++17", "-fsyntax-only", "-Wall", "-Wno-unused-function", "-Iinclude",
                          "-Ihost_stubs", "src/main.cpp"], folder)
            log.append(syntax.stdout + syntax.stderr)
            checks.append({"code": "FW_SOURCE_CHECK", "status": "PASS" if syntax.returncode == 0 else "FAIL",
                           "message": ("main.cpp compiles against stubs of the Arduino-ESP32 and library APIs it uses."
                                       if syntax.returncode == 0 else "main.cpp does not compile against the API stubs."),
                           "artifact": "firmware/build.log",
                           "evidence": "Syntax and type check only; the stubs are not the real library headers."})
        except (OSError, subprocess.TimeoutExpired) as error:
            checks.append({"code": "FW_SOURCE_CHECK", "status": "UNKNOWN", "message": f"The compiler did not run: {error}."})
    pio = platformio()
    if pio and os.environ.get("CRAFTORS_TARGET_BUILD", "1") != "0":
        checks.append(target_build(pio, folder, log))
    else:
        checks.append({"code": "FW_TARGET_BUILD", "status": "UNKNOWN",
                       "message": "PlatformIO is not installed on the build server, so the ESP32 binary was not "
                                  "built. Run `pio run` in the firmware folder." if not pio else
                                  "The ESP32 target build is turned off on this server (CRAFTORS_TARGET_BUILD=0).",
                       "source_url": "https://docs.platformio.org/en/latest/core/installation/index.html"})
    (folder / "build.log").write_text("\n".join(log)[-80000:], encoding="utf-8")
    import json
    (folder / "build-report.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    statuses = {row["status"] for row in checks}
    status = "FAIL" if "FAIL" in statuses else "PASS" if {"FW_LOGIC_TESTS", "FW_SOURCE_CHECK"} <= {
        row["code"] for row in checks if row["status"] == "PASS"} else "UNKNOWN"
    summary = {"status": status, "code": "FW_GENERATED" if status != "FAIL" else "FW_COMPILATION_FAILED",
               "message": "ESP32 firmware generated from the engineering specification; see the firmware checks.",
               "artifact": "firmware/README.md", "target": "esp32-devkit"}
    return summary, checks
