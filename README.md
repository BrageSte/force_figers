# 4-Channel Finger Load System

Per-finger load measurement using Arduino UNO + 4× HX711 load cell amplifiers, with a live desktop UI.

## Wiring

| Channel | Finger (Right) | DOUT Pin | SCK Pin |
|---------|----------------|----------|---------|
| CH1     | Index          | 2        | 6       |
| CH2     | Middle         | 3        | 7       |
| CH3     | Ring           | 4        | 8       |
| CH4     | Pinky          | 5        | 9       |

Each HX711 module connects its **DOUT** and **SCK** to the pins above. Power the HX711 modules from the UNO's 5V and GND.

## Arduino Setup

1. Install the **HX711** library by Bogdan Necula (Bogde) via Arduino Library Manager.
2. Open `firmware/firmware.ino` in the Arduino IDE.
3. Select board: **Arduino UNO**, select the correct port.
4. Upload.

The firmware streams CSV at 115200 baud: `ms,v1,v2,v3,v4`
where values are either raw counts (`RAW` mode) or kilograms (`KG` mode).

## Desktop App Setup (macOS)

```bash
cd app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run_app.sh
```

## Calibration

Calibrate each channel individually using a known weight:

1. Set app to **Mode: KG**.
2. **Tare** — remove all load from the sensors, then press **Tare**.
3. **Apply known load** — hang a known mass (e.g. 5.00 kg) on the channel you want to calibrate.
4. In **Calibration (KG)** panel:
   - Select channel (1–4)
   - Set known load in kg
   - Press **Calibrate Channel**
5. Press **Read Factors** to fetch calibration values and verify they look sane.
6. Repeat for each channel.

Calibration factors are saved to EEPROM and persist across reboots. Tare offsets are runtime-only.

## Usage

1. Launch the app and select your serial port, then click **Connect**.
2. Choose **Right** or **Left** hand (Left flips the display order so Index is always the innermost finger).
3. Press **Tare** with no load on the sensors.
4. Default mode is **RAW** (`cnt`) to verify sensor signal quickly before calibration.
5. Press **Mode: RAW/KG** to switch units. In RAW mode, session stats/logging are disabled.
6. Press **Visning: 0.1 / 0.001** to switch between cleaner rounded readout (0.1 kg) and fine precision.
7. In KG mode, a single lift starts automatically when total force ≥ 1.00 kg.
8. The lift auto-stops when total force drops below 0.50 kg for 300 ms.
9. Use **Nytt Løft** / **Reset Løft** for one-by-one attempts.
10. Use **Start Økt / Stopp Økt** to track a whole workout (number of lifts + best/siste lift).
11. Live Distribution bars use dynamic scale so the highest finger is close to the top for easier comparison.

## CSV Logging

Each detected session is automatically saved to `app/logs/session_YYYYMMDD_HHMMSS.csv` with columns:

```
ms,kg1,kg2,kg3,kg4,total
```

## Serial Protocol

**Firmware → App** (stream at ~50 Hz):
```
<millis>,<kg1>,<kg2>,<kg3>,<kg4>\n
```

**App → Firmware** (commands):
| Command | Description |
|---------|-------------|
| `t` | Tare all channels (zero offsets) |
| `c <ch> <kg>` | Calibrate channel 1–4 with known mass |
| `p` | Print calibration debug info |
| `m raw` | Stream raw counts (delta from tare) |
| `m kg` | Stream calibrated kilograms |

Lines starting with `#` are firmware status/debug messages and are now shown in the app calibration log.

## Troubleshooting

- **Port busy**: Close Arduino Serial Monitor before connecting the app.
- **Noisy readings**: Ensure solid wiring, short leads between HX711 and load cells. Tare after the system has warmed up (~30 s).
- **Wrong channel mapping**: Verify DOUT/SCK pin wiring matches the table above. Use `p` command to inspect per-channel values.
- **No data in app**: Check baud rate is 115200. Try pressing Refresh to rescan ports.
- **Negative values**: Normal due to sensor drift. Tare to reset. Negative values are allowed and displayed.
