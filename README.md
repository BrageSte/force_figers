# Finger Force Analyzer (v1)

Desktop-app for 4-kanals fingerkraft (Index, Middle, Ring, Pinky) via Arduino USB/Serial.
Bygd med PySide6 + pyqtgraph, med moderne dashboard-shell, live analyse og per-finger metrikker.

## Features (v1)

- Live-plot av `Total + 4 fingre` med ring-buffer
- Nytt profesjonelt shell:
  - venstre navigasjon
  - toppbar med connection-status, sample rate og recording-chip
  - automatisk scroll i tabs med mye innhold
- LIVE er nå dock-basert:
  - paneler kan dras/flyttes
  - paneler kan resizes med splitter-håndtak
- Globalt `light_clean` tema med design tokens + gjenbrukbare UI-komponenter
- Dynamisk lastfordelingsgraf (% per finger) som autoskalerer mot faktisk maks i øyeblikket
- Visningsknapp for `Readable` (0.1) vs `Detailed` (0.001) i live kg-visning
- Input-format: CSV og JSON
  - CSV: `t_ms,f_index,f_middle,f_ring,f_pinky`
  - JSON: `{"t_ms":123,"f":[x0,x1,x2,x3]}`
- Input mode:
  - `MODE_KG_DIRECT` (verdier tolkes som kg)
  - `MODE_RAW` (verdier kalibreres i app: `(raw-offset)*scale`)
- Hand toggle `Right/Left`
  - intern lagring alltid `[Index, Middle, Ring, Pinky]`
  - UI speiles for Left
- Auto-segmentering av efforts med justerbare terskler
- Analytics per effort:
  - Peak total/per finger
  - Time to peak
  - RFD 0-100ms / 0-200ms (kg/s + N/s)
  - TUT, avg hold force
  - Finger imbalance index
  - Load variation CV
  - Dominant switch count
  - Load shift rate
  - Stabilization time
  - Ring+Pinky share
- Session summary/fatigue:
  - trend i peak, best vs snitt, first->last drop
- Historikk:
  - sessioner lagres som JSON
  - efforts kan eksporteres til CSV
  - sammenligning av to sessions
- SimulatedDataSource for utvikling/testing
- BLE-klargjøring:
  - source-type `BLE_UART` i UI/settings
  - felles parser for serial/BLE payload
  - sikker fallback-melding hvis BLE ikke er konfigurert/implementert

## Project Structure

```text
app/
  acquisition/
    base.py
    parsing.py
    serial_source.py
    simulated_source.py
  calibration/
    manager.py
    wizard.py
  analytics/
    models.py
    smoothing.py
    segmentation.py
    metrics.py
    session_analyzer.py
  persistence/
    settings_store.py
    session_store.py
  ui/
    main_window.py
    theme.py
    viewmodels.py
    widgets/
      components.py
    tabs/
      live_tab.py
      test_tab.py
      session_tab.py
      history_tab.py
      calibration_tab.py
  tests/
    test_ble_source_config.py
    test_parser_and_settings.py
    test_segmentation.py
    test_rfd.py
    test_load_shift_and_switch.py
    test_drift_steadiness.py
  main.py
  run_app.sh
```

## Run

```bash
cd app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run_app.sh
```

## Tabs

- `LIVE`:
  - connect/disconnect, recording, hand toggle, tare/reset
  - KPI cards for total + fingre
  - dynamisk lastfordelingsgraf (autoskalert)
  - precision-toggle for avrundet/detaljert kg-visning
  - current/last effort panel (peak + RFD)
- `TEST`:
  - Max Pull / Hang test med countdown
- `ØKTANALYSE`:
  - efforts-tabell + detaljplot (kg og finger%)
- `HISTORIKK`:
  - filtrering, load session, compare sessions, CSV-export
- `KALIBRERING & SETTINGS`:
  - per-finger offset/scale
  - tare + 2-stegs calibrate wizard
  - input mode, smoothing, segmentering, stabilization-parametre
  - preferred source + BLE config-felter (device/UUID)

## Settings / Persistence

- Settings: `app/data/settings.json`
- Sessions: `app/data/sessions/*.json`
- Effort CSV export: `app/data/sessions/<session_id>_efforts.csv`

## BLE UART Contract (ESP32-ready)

- Transport: BLE notify stream med newline-delimited tekstlinjer.
- Payload-format (samme som serial):
  - CSV: `t_ms,f_index,f_middle,f_ring,f_pinky`
  - JSON: `{"t_ms":123456,"f":[x0,x1,x2,x3]}`
- Legacy CSV støttes også uten `t_ms`: `f_index,f_middle,f_ring,f_pinky` (lokal fallback timestamp).
- Anbefalt oppdateringsfrekvens: `20-50 Hz` for stabil desktop-opplevelse.

## Tests

```bash
cd app
.venv/bin/python -m pytest -q
```
