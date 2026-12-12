/*
 * ============================================================================
 * AERQON JO - Field Node Firmware (ESP32)
 * Team NEXORA (ID: RC2-N5ZZBPZA) | RoboCraft 2.0.0 - Track 05 (Floods)
 * ============================================================================
 * Hardware Pinout (Common GND, HW-131 Separate 5V/3.3V Rails + 100uF Cap):
 *   - I2C (OLED SSD1306 0x3C & INA219 0x40): SDA = GPIO 21, SCL = GPIO 22
 *   - HC-SR04 Ultrasonic (Water Level)     : TRIG = GPIO 25, ECHO = GPIO 26
 *   - B50K Potentiometer (Flow Rate Sim)   : GPIO 34 (ADC)
 *   - HW-201 IR Sensor (Debris/Gate)       : GPIO 27 (Active-LOW)
 *   - DHT11 (Temp & Humidity)              : GPIO 14
 *   - 2-Ch Active-LOW Relay (Cutoff)       : CH1 = GPIO 18, CH2 = GPIO 19
 *   - SG90 Servo (Flood Gate)              : GPIO 23
 *   - Buzzer + Red LED (Alarm)             : GPIO 16
 *   - Green LED (Normal Status)            : GPIO 17
 *
 * Serial Protocol (115200 baud, JSON Telemetry + Human-OK Commands):
 *   - Receives: "APPROVE" -> Triggers Relay Cutoff, Closes Gate, Activates Alarm
 *   - Receives: "RESET"   -> Restores Normal Monitoring State
 *
 * Required Arduino Libraries:
 *   - Adafruit GFX Library, Adafruit SSD1306, Adafruit INA219
 *   - DHT sensor library (Adafruit), ESP32Servo
 * ============================================================================
 */

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Adafruit_INA219.h>
#include <DHT.h>
#include <ESP32Servo.h>

// -------------------- Pin Definitions --------------------
#define SDA_PIN          21
#define SCL_PIN          22

#define TRIG_PIN         25
#define ECHO_PIN         26
#define FLOW_POT_PIN     34
#define IR_SENSOR_PIN    27
#define DHT_PIN          14
#define DHT_TYPE         DHT11

#define RELAY_1_PIN      18   // Active-LOW: LOW = Isolated/ON, HIGH = Normal/OFF
#define RELAY_2_PIN      19   // Active-LOW: Auxiliary Cutoff
#define SERVO_PIN        23
#define ALARM_PIN        16   // Buzzer + Red LED
#define GREEN_LED_PIN    17   // Normal Status LED

// -------------------- Display & Calibration --------------------
#define SCREEN_WIDTH     128
#define SCREEN_HEIGHT    64
#define OLED_ADDR        0x3C

// Tank/channel reference height in cm (adjust to your physical demo setup)
const float CHANNEL_DEPTH_CM = 30.0;
const int   GATE_OPEN_ANGLE  = 0;
const int   GATE_CLOSE_ANGLE = 90;

// -------------------- Objects --------------------
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);
Adafruit_INA219  ina219;
DHT              dht(DHT_PIN, DHT_TYPE);
Servo            floodGate;

bool oledReady   = false;
bool inaReady    = false;

// -------------------- System State --------------------
String systemState    = "MONITORING"; // MONITORING | ISOLATED_HUMAN_OK
bool   relayIsolated  = false;
bool   gateClosed     = false;

unsigned long lastTelemetryMs = 0;
const unsigned long TELEMETRY_INTERVAL_MS = 1000;

// Cached sensor readings
float waterLevelCm = 0.0;
int   flowSimPct   = 0;
float busVoltageV  = 0.0;
float currentMa    = 0.0;
float tempC        = 0.0;
float humidityPct  = 0.0;
bool  irDetected   = false;

// -------------------- Sensor Helpers --------------------
float readWaterLevelCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  long duration = pulseIn(ECHO_PIN, HIGH, 25000); // 25ms timeout
  if (duration == 0) return waterLevelCm;         // Keep last valid reading

  float distanceCm = (duration * 0.0343f) / 2.0f;
  float level = CHANNEL_DEPTH_CM - distanceCm;
  if (level < 0.0f) level = 0.0f;
  if (level > CHANNEL_DEPTH_CM) level = CHANNEL_DEPTH_CM;
  return level;
}

void readAllSensors() {
  waterLevelCm = readWaterLevelCm();

  int potRaw = analogRead(FLOW_POT_PIN);
  flowSimPct = map(potRaw, 0, 4095, 0, 100);

  irDetected = (digitalRead(IR_SENSOR_PIN) == LOW);

  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) tempC = t;
  if (!isnan(h)) humidityPct = h;

  if (inaReady) {
    busVoltageV = ina219.getBusVoltage_V();
    currentMa   = ina219.getCurrent_mA();
  }
}

// -------------------- Actuators & Human-OK Actions --------------------
void applyHumanApprovedIsolation() {
  systemState   = "ISOLATED_HUMAN_OK";
  relayIsolated = true;
  gateClosed    = true;

  // Active-LOW relays: LOW activates cutoff
  digitalWrite(RELAY_1_PIN, LOW);
  digitalWrite(RELAY_2_PIN, LOW);

  floodGate.write(GATE_CLOSE_ANGLE);

  digitalWrite(ALARM_PIN, HIGH);
  digitalWrite(GREEN_LED_PIN, LOW);
}

void resetToMonitoring() {
  systemState   = "MONITORING";
  relayIsolated = false;
  gateClosed    = false;

  // Active-LOW relays: HIGH releases cutoff
  digitalWrite(RELAY_1_PIN, HIGH);
  digitalWrite(RELAY_2_PIN, HIGH);

  floodGate.write(GATE_OPEN_ANGLE);

  digitalWrite(ALARM_PIN, LOW);
  digitalWrite(GREEN_LED_PIN, HIGH);
}

// -------------------- OLED Rendering --------------------
void updateOled() {
  if (!oledReady) return;

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);

  display.setCursor(0, 0);
  display.println("AERQON JO Field Node");
  display.drawLine(0, 10, 127, 10, SSD1306_WHITE);

  display.setCursor(0, 14);
  display.print("State: ");
  display.println(relayIsolated ? "ISOLATED_OK" : "MONITORING");

  display.setCursor(0, 26);
  display.print("Water: ");
  display.print(waterLevelCm, 1);
  display.print("cm F:");
  display.print(flowSimPct);
  display.println("%");

  display.setCursor(0, 38);
  display.print("Power: ");
  display.print(busVoltageV, 1);
  display.print("V ");
  display.print(currentMa, 0);
  display.println("mA");

  display.setCursor(0, 50);
  display.print("T:");
  display.print(tempC, 0);
  display.print("C H:");
  display.print(humidityPct, 0);
  display.print("% IR:");
  display.println(irDetected ? "YES" : "NO");

  display.display();
}

// -------------------- JSON Telemetry Output --------------------
void publishTelemetryJson() {
  Serial.print("{\"node\":\"AERQON_FIELD_NODE_01\"");
  Serial.print(",\"state\":\"");        Serial.print(systemState); Serial.print("\"");
  Serial.print(",\"water_level_cm\":"); Serial.print(waterLevelCm, 1);
  Serial.print(",\"flow_sim_pct\":");   Serial.print(flowSimPct);
  Serial.print(",\"bus_voltage_v\":");  Serial.print(busVoltageV, 2);
  Serial.print(",\"current_ma\":");     Serial.print(currentMa, 1);
  Serial.print(",\"temp_c\":");         Serial.print(tempC, 1);
  Serial.print(",\"humidity_pct\":");   Serial.print(humidityPct, 1);
  Serial.print(",\"ir_detected\":");    Serial.print(irDetected ? "true" : "false");
  Serial.print(",\"relay_isolated\":"); Serial.print(relayIsolated ? "true" : "false");
  Serial.print(",\"gate_closed\":");    Serial.print(gateClosed ? "true" : "false");
  Serial.println("}");
}

// -------------------- Serial Command Handler --------------------
void handleSerialCommands() {
  if (!Serial.available()) return;

  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  cmd.toUpperCase();

  if (cmd == "APPROVE") {
    applyHumanApprovedIsolation();
    updateOled();
    publishTelemetryJson();
  } else if (cmd == "RESET") {
    resetToMonitoring();
    updateOled();
    publishTelemetryJson();
  }
}

// -------------------- Setup & Loop --------------------
void setup() {
  Serial.begin(115200);
  Wire.begin(SDA_PIN, SCL_PIN);

  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(IR_SENSOR_PIN, INPUT);

  // Initialize Active-LOW relays to OFF (HIGH) before setting OUTPUT
  digitalWrite(RELAY_1_PIN, HIGH);
  digitalWrite(RELAY_2_PIN, HIGH);
  pinMode(RELAY_1_PIN, OUTPUT);
  pinMode(RELAY_2_PIN, OUTPUT);

  pinMode(ALARM_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);

  floodGate.attach(SERVO_PIN);
  dht.begin();

  if (display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
    oledReady = true;
  }
  if (ina219.begin()) {
    inaReady = true;
  }

  resetToMonitoring();
  readAllSensors();
  updateOled();
  publishTelemetryJson();
}

void loop() {
  handleSerialCommands();

  unsigned long now = millis();
  if (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryMs = now;
    readAllSensors();
    updateOled();
    publishTelemetryJson();
  }
}