/*
 * Arcadia coin bridge — DG600F (pulse mode) -> USB serial.
 *
 * Counts the pulse burst the DG600F emits for each coin and sends one line
 * "C:<n>\n" over USB serial at 115200 baud, where <n> is the pulse count for
 * that coin. Arcadia maps <n> -> credits via [coins] in config/arcadia.toml.
 *
 * -------------------------------------------------------------------------
 * WIRING (confirm against your unit / the DG600F manual before powering up):
 *
 *   DG600F  +12V   -> 12V supply (+)
 *   DG600F  GND    -> 12V supply (-)  AND  Arduino GND   (common ground REQUIRED)
 *   DG600F  COUNTER/COIN (pulse, active-low open-collector) -> Arduino D2
 *
 * The COUNTER output is an open-collector NPN: it idles open and pulls the line
 * to GND for each pulse. We enable the Arduino's internal pull-up to 5V, so the
 * line idles HIGH and each pulse drives it LOW — safe 5V logic, no 12V on any
 * Arduino pin.
 *
 *   >>> SAFETY: if your unit instead DRIVES the line to 12V (push-pull, not
 *   >>> open-collector), do NOT connect it directly. Use an optocoupler
 *   >>> (e.g. PC817) or a voltage divider. Check with a multimeter first:
 *   >>> idle voltage on the COUNTER line should read ~5V (pulled up by the
 *   >>> Arduino), not 12V.
 *
 * DG600F SETUP (via its button + LED display, see manual):
 *   - Output mode: PULSE (not serial).
 *   - Pulses-per-coin: set each coin's value to the pulse count you want it to
 *     report (that becomes <n>). E.g. penny=1, nickel=5, dime=10, quarter=25,
 *     to match the default [coins] table — or pick your own and update config.
 *   - Pulse period (param A2): 25/45/65/100 ms. Keep it BELOW COIN_END_GAP_MS.
 * -------------------------------------------------------------------------
 *
 * Board: any Uno / Nano / Pro Micro. D2 and D3 are the interrupt-capable pins
 * on the Uno/Nano; this uses D2.
 */

const uint8_t  COIN_PIN        = 2;    // interrupt-capable (Uno/Nano: D2 or D3)
const uint16_t COIN_END_GAP_MS = 300;  // a burst is "done" after this quiet gap
const uint16_t DEBOUNCE_MS     = 12;   // ignore edges closer together than this

volatile uint16_t pulseCount  = 0;
volatile uint32_t lastPulseMs = 0;

void onPulse() {
  uint32_t now = millis();
  if (now - lastPulseMs >= DEBOUNCE_MS) {
    pulseCount++;
    lastPulseMs = now;
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(COIN_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(COIN_PIN), onPulse, FALLING);
  Serial.println("ARCADIA-COIN v1");
  Serial.println("READY");
}

void loop() {
  if (pulseCount > 0) {
    noInterrupts();
    uint16_t count = pulseCount;
    uint32_t last  = lastPulseMs;
    interrupts();

    // Burst complete once the line has been quiet for COIN_END_GAP_MS.
    if (millis() - last >= COIN_END_GAP_MS) {
      Serial.print("C:");
      Serial.println(count);
      noInterrupts();
      pulseCount = 0;
      interrupts();
    }
  }
}
