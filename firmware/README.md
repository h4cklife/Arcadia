# Arcadia coin bridge (Arduino + DG600F)

This turns a **DG600F coin acceptor** into a USB device Arcadia can read on a
**laptop or a Raspberry Pi**. The Arduino reads the DG600F's pulse output,
groups each coin's pulse burst, and sends `C:<n>` lines over USB serial. Arcadia
maps `<n>` → credits via the `[coins]` table in `config/arcadia.toml`.

```
 DG600F  ──12V pulses──►  Arduino  ──USB serial "C:<n>"──►  laptop / Pi (Arcadia)
```

The computer never touches the 12 V side — the Arduino is the isolation point.

## 1. Wire it

> ⚠️ **Never connect 12 V to an Arduino pin.** The DG600F COUNTER output is an
> open-collector NPN (it pulls the line to ground per pulse). We use the
> Arduino's internal pull-up to **5 V**, so the pin only ever sees 0/5 V.
> Measure the idle voltage on the COUNTER line with a multimeter first — it
> should read ~5 V (pulled up by the Arduino), not 12 V. If your unit *drives*
> the line to 12 V, add an **optocoupler (e.g. PC817)** or a voltage divider.

| DG600F wire | Connect to |
|---|---|
| +12 V | 12 V supply (+) |
| GND | 12 V supply (−) **and** Arduino GND (common ground is required) |
| COUNTER / COIN (pulse) | Arduino **D2** |

## 2. Program the DG600F (its button + LED display — see its manual)

- **Output mode: PULSE** (not serial).
- **Pulses per coin:** set each coin denomination's value to the pulse count you
  want it to report. To match the default `[coins]` table, e.g. penny = 1,
  nickel = 5, dime = 10, quarter = 25. (Pick any scheme — just mirror it in
  `config/arcadia.toml`.)
- **Pulse period (param A2):** 25 / 45 / 65 / 100 ms. Keep it below the
  firmware's `COIN_END_GAP_MS` (300 ms).

## 3. Flash the firmware

Open `arduino_coin/arduino_coin.ino` in the Arduino IDE, pick your board/port,
and upload. On boot it prints `ARCADIA-COIN v1` then `READY` at 115200 baud.

## 4. Test before wiring into Arcadia

```bash
pip install -e '.[serial]'
python scripts/coin_test.py --port /dev/ttyACM0     # or /dev/ttyUSB0, COM3…
```
Drop coins — you should see `coin: 25 pulses -> +25 units ($0.25)`. This does
**not** touch the ledger, so it's safe for calibration.

## 5. Turn it on in Arcadia

In `config/arcadia.toml`:
```toml
[coin_acceptor]
backend = "serial"
serial_port = "/dev/ttyACM0"   # yours may differ (see below)
serial_baud = 115200
```
Now `arcadia-creditd` reads coins from the bridge and credits the balance live.

### Finding the serial port
- **Linux:** `/dev/ttyACM0` (Uno/Leonardo) or `/dev/ttyUSB0` (Nano/CH340). Run
  `ls /dev/ttyACM* /dev/ttyUSB*` before and after plugging in. You may need to
  be in the `dialout` group: `sudo usermod -aG dialout $USER` (re-login).
- **Windows:** a `COM#` port (see Device Manager).

### Protocol (Arduino → host)
- `ARCADIA-COIN v1` / `READY` on boot (ignored by Arcadia).
- `C:<n>` per coin, where `<n>` is the pulse count.
