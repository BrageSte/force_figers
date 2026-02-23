/*
 * 4-Channel Finger Load Cell Firmware
 * Arduino UNO + 4× HX711
 *
 * Pin mapping:
 *   CH1 (Index)  — DOUT 2, SCK 6
 *   CH2 (Middle) — DOUT 3, SCK 7
 *   CH3 (Ring)   — DOUT 4, SCK 8
 *   CH4 (Pinky)  — DOUT 5, SCK 9
 *
 * Serial protocol (115200 baud):
 *   Output: ms,kg1,kg2,kg3,kg4\n  (~50 Hz)
 *   Commands:
 *     t            — tare all channels
 *     c <ch> <kg>  — calibrate channel (1-4) with known mass
 *     p            — print calibration info
 */

#include <HX711.h>
#include <EEPROM.h>

#define NUM_CH 4
#define BAUD 115200
#define LOOP_MS 20        // ~50 Hz
#define EEPROM_VER 0xA1
#define EEPROM_ADDR 0     // version(1) + 4 floats(16) = 17 bytes

// Pin assignments: {DOUT, SCK}
static const uint8_t PINS[NUM_CH][2] = {
  {2, 6}, {3, 7}, {4, 8}, {5, 9}
};

HX711 scale[NUM_CH];

long   offset_counts[NUM_CH];  // runtime tare offsets
float  kg_per_count[NUM_CH];   // persistent calibration factors
float  last_kg[NUM_CH];        // fallback values

static const float DEFAULT_KG_PER_COUNT = 0.0f;

// ── EEPROM helpers ──────────────────────────────────────────────

void loadCalibration() {
  if (EEPROM.read(EEPROM_ADDR) != EEPROM_VER) {
    for (int i = 0; i < NUM_CH; i++) kg_per_count[i] = DEFAULT_KG_PER_COUNT;
    return;
  }
  for (int i = 0; i < NUM_CH; i++) {
    EEPROM.get(EEPROM_ADDR + 1 + i * sizeof(float), kg_per_count[i]);
    // sanity: reject NaN / inf / zero
    if (isnan(kg_per_count[i]) || isinf(kg_per_count[i])) {
      kg_per_count[i] = DEFAULT_KG_PER_COUNT;
    }
  }
}

void saveCalibration() {
  EEPROM.update(EEPROM_ADDR, EEPROM_VER);
  for (int i = 0; i < NUM_CH; i++) {
    EEPROM.put(EEPROM_ADDR + 1 + i * sizeof(float), kg_per_count[i]);
  }
}

// ── Command handling ────────────────────────────────────────────

void handleSerial() {
  if (!Serial.available()) return;

  String line = Serial.readStringUntil('\n');
  line.trim();
  if (line.length() == 0) return;

  char cmd = line.charAt(0);

  if (cmd == 't') {
    // Tare: capture current raw as offset for all channels
    for (int i = 0; i < NUM_CH; i++) {
      if (scale[i].is_ready()) {
        offset_counts[i] = scale[i].read();
      }
    }
    Serial.println("# tare ok");

  } else if (cmd == 'c') {
    // Calibrate: c <ch 1-4> <known_kg>
    int ch;
    float known_kg;
    if (sscanf(line.c_str() + 1, "%d %f", &ch, &known_kg) != 2) {
      Serial.println("# err: usage: c <ch 1-4> <kg>");
      return;
    }
    if (ch < 1 || ch > 4) {
      Serial.println("# err: ch must be 1-4");
      return;
    }
    int idx = ch - 1;
    if (!scale[idx].is_ready()) {
      Serial.println("# err: channel not ready");
      return;
    }
    long raw = scale[idx].read();
    long delta = raw - offset_counts[idx];
    if (abs(delta) < 100) {
      Serial.println("# err: delta too small, add load first");
      return;
    }
    if (known_kg == 0.0f) {
      Serial.println("# err: known_kg must be nonzero");
      return;
    }
    kg_per_count[idx] = known_kg / (float)delta;
    saveCalibration();
    Serial.print("# cal ch");
    Serial.print(ch);
    Serial.print(" factor=");
    Serial.println(kg_per_count[idx], 10);

  } else if (cmd == 'p') {
    // Print calibration debug info including live raw count
    for (int i = 0; i < NUM_CH; i++) {
      Serial.print("# ch");
      Serial.print(i + 1);
      Serial.print(" offset=");
      Serial.print(offset_counts[i]);
      Serial.print(" kg_per_count=");
      Serial.print(kg_per_count[i], 10);
      Serial.print(" last_kg=");
      Serial.print(last_kg[i], 4);
      if (scale[i].is_ready()) {
        Serial.print(" raw=");
        Serial.print(scale[i].read());
      } else {
        Serial.print(" raw=NOT_READY");
      }
      Serial.println();
    }
  }
}

// ── Setup & Loop ────────────────────────────────────────────────

void setup() {
  Serial.begin(BAUD);

  for (int i = 0; i < NUM_CH; i++) {
    scale[i].begin(PINS[i][0], PINS[i][1]);
    offset_counts[i] = 0;
    last_kg[i] = 0.0f;
  }

  loadCalibration();
  Serial.println("# boot ok");
}

void loop() {
  unsigned long t0 = millis();

  // Read all channels
  for (int i = 0; i < NUM_CH; i++) {
    if (scale[i].is_ready()) {
      long raw = scale[i].read();
      last_kg[i] = (float)(raw - offset_counts[i]) * kg_per_count[i];
    }
    // else: keep last_kg[i] as fallback
  }

  // Stream CSV line
  Serial.print(t0);
  for (int i = 0; i < NUM_CH; i++) {
    Serial.print(',');
    Serial.print(last_kg[i], 3);
  }
  Serial.println();

  handleSerial();

  // Pace to ~50 Hz
  unsigned long elapsed = millis() - t0;
  if (elapsed < LOOP_MS) {
    delay(LOOP_MS - elapsed);
  }
}
