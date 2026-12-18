# Hydra 10 RGB Control (USB Wired & 2.4 GHz)

Dual-mode software RGB control for the **Portronics Hydra 10**:
- **USB Wired (`258A:010C`):** transient RAM live-streaming command `0x08` on 520-byte HID Feature report `0x06` (`0xFF00` `MI_01&Col06`), supporting **30–60 FPS** animations, low-latency Screen Sync, and beat-reactive Music Sync.
- **2.4 GHz Wireless (`3554:FA09`):** verified live-lighting command `0x88` on 19-byte HID Output report `0x13` (`0xFF02`).

> **Status: v2.1.0 Studio Redesign (2026-12-18) · 2.4 GHz (`0x88`) & USB Wired (`0x08`) verified.**
> Neither transport implements non-volatile config command `0x04` or touches firmware/EEPROM — stop streaming and firmware lighting resumes automatically. See `docs/verification.md`.

---

## Project layout

```
hydra10-rgb/
├── gui_qt.py            entry point (PySide6 + single-instance IPC + AppUserModelID)
├── PortronicsHydra10.spec  PyInstaller one-file build spec
├── hydra_ui/            Qt Studio shell, 6 pages, automation, theme, updater, widgets
├── backend/             hardware backend (rgb_controller.py, 0x08/0x88 transient-only)
├── assets/              hybrid DIB+PNG multi-size application icons
├── launchers/           build_exe.bat & console-free Windows launcher
├── installer/           Inno Setup installer script (PortronicsHydra10.iss)
├── docs/                hardware, protocol, safety, rollback, verification
├── legacy/              old Tkinter GUI (reference only)
├── tools/               icon generator, shortcut & cache helpers, HID diagnostics
├── requirements.txt
└── README.md
```

| Path | Purpose |
|---|---|
| `docs/hardware_report.md` | USB/HID identification of the receiver |
| `docs/protocol_analysis.md` | verified frame format, checksum, LED map, limits |
| `docs/safety_report.md` | risks, prohibitions, approval gate |
| `docs/rollback.md` | exact recovery procedure |
| `docs/verification.md` | on-hardware and GUI verification log |
| `backend/rgb_controller.py` | controller, 13-effect engine + CLI (read-only by default) |
| `gui_qt.py` | PySide6 desktop GUI entry point (`--minimized` supported) |
| `PortronicsHydra10.spec` | PyInstaller build specification |
| `hydra_ui/` | Qt shell, Dashboard, Lighting Studio, Sync Studio, Keybinds, Profiles & Auto, Settings |
| `hydra_ui/automation.py` | foreground app monitor, idle auto-dim timer, system monitor, reactive watcher |
| `hydra_ui/config.py` | persistent `settings.json` & Windows Startup registry helpers |
| `hydra_ui/updater.py` | non-blocking GitHub Releases update checker |
| `hydra_ui/remap.py` | host-side Windows keyboard hook and binding storage |
| `legacy/gui.py` | legacy Tkinter GUI (kept for reference) |
| `assets/app_icon.ico` | multi-size hybrid DIB+PNG (16..128 DIB + 256 PNG) app/shortcut icon |
| `installer/PortronicsHydra10.iss` | Inno Setup Windows installer script (`v2.1.0`) |
| `launchers/Launch Hydra 10 RGB.cmd` | console-free launcher |
| `launchers/build_exe.bat` | icon generation + PyInstaller `.exe` + shortcut build script |
| `tools/generate_icon.py` | generates Windows-compatible hybrid DIB+PNG `.ico` assets |
| `tools/create_shortcut.ps1` | creates/updates repo and Desktop `.lnk` shortcuts |
| `tools/refresh_icon_cache.ps1` | refreshes Windows Shell icon cache safely |
| `tools/discover_hid.py` | read-only HID enumeration + descriptor parser |
| `tools/dump_descriptor.py` | read-only report-descriptor dump |
| `tools/snapshot.ps1` | records PnP/driver config locally |
| `profiles/` | saved lighting profiles (seeded with starter presets on first launch) |

---

## Requirements

- Windows 10/11
- Python 3.12+ (tested: 3.12.10 with `hidapi`, and 3.15.2 with `hid` + `hidapi.dll`)
- Either a **USB-C cable (Wired mode)** or the **2.4 GHz receiver plugged in** (Bluetooth is not supported)

```powershell
python -m pip install -r requirements.txt
```

Core needs `hidapi` (or, on Python 3.15 where `hidapi` has no prebuilt wheel,
the pure-Python `hid` package paired with the 64-bit `hidapi.dll` in the
project root; `backend/rgb_controller.py` registers the DLL path and provides
a `_HidDeviceCompat` adapter with `write()` + `send_feature_report()` while
enforcing transient `0x08` / `0x88`-only safety). `PySide6` provides the Qt GUI.
`Pillow`, `numpy`, and `soundcard` enable the optional screen-sync and
music-reactive effects (Screen Sync uses fast Win32 GDI `StretchBlt` on Windows
with Pillow fallback).

### Download & Run Without Python (Recommended for End-Users)

1. Download **`PortronicsHydra10.exe`** (or **`PortronicsHydra10-Setup.exe`**) from the [GitHub Releases](https://github.com/ghoshshovon80-lang/portronics-hydra-10/releases) page.
2. Connect the Hydra 10 keyboard in **USB Wired mode** or plug in your **2.4 GHz USB receiver**.
3. Double-click `PortronicsHydra10.exe` — no Python installation is required.
   - **Single-Instance & System Tray:** Launching the app when it is already open focuses the existing window instead of creating duplicates. Minimizing or closing (`✕`) sends the app to the **Windows System Tray** so lighting, auto-reconnect, and host-side key bindings stay active; click the tray icon to reopen, or right-click $\rightarrow$ **Exit** to quit completely.
   - **Seamless Wired ↔ 2.4 GHz Auto-Switch:** Automatically detects `258A:010C` (USB Wired) and `3554:FA09` (2.4 GHz Dongle) hot-plug transitions without restarting the app, recovers automatically from transient USB `HidD_SetFeature (0x0000001F)` hiccups, and resumes active lighting seamlessly.
   - **Software-Only Disconnect Shortcut (`Fn + Esc`):** Press **`Fn + Esc`** (or `Ctrl + Alt + Esc`) in either USB Wired or 2.4 GHz mode to cleanly release only the software RGB interface and return lighting to onboard hardware modes without interrupting typing. Click **Reconnect RGB** (in the banner or system tray) to resume software control anytime.
   - *(Note: If Windows Defender / SmartScreen warns about an unsigned app, click **More info $\rightarrow$ Run anyway**. On PCs with **Smart App Control** enabled, run from Python source using `launchers/Launch Hydra 10 RGB.cmd` instead.)*

### Double-click launcher (from source)

- `launchers/Launch Hydra 10 RGB.cmd` starts the Qt GUI with `pythonw`, so no
  console window appears.
- `Portronics Hydra 10.lnk` (on the Desktop / Start Menu) launches the standalone
  application directly with the custom RGB keyboard icon.

### Build Standalone `.exe` from Source

Run `launchers\build_exe.bat` or execute:

```powershell
python -m pip install pyinstaller
python tools\generate_icon.py
python -m PyInstaller --noconfirm --clean PortronicsHydra10.spec
```

The output is `dist/PortronicsHydra10.exe`. To create/update the Desktop shortcut and refresh the Windows icon cache:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\create_shortcut.ps1 -Desktop
powershell -NoProfile -ExecutionPolicy Bypass -File tools\refresh_icon_cache.ps1
```

To build a Windows Start Menu + Desktop installer (`PortronicsHydra10-Setup.exe`), compile
`installer/PortronicsHydra10.iss` with Inno Setup 6+.

---

## Safety model

- **Only** command `0x88` (live lighting) is implemented. It is built by a
  function that hard-codes the byte and asserts it on every chunk.
- The config command `0x04` — documented to write non-volatile storage and to
  have stopped a keyboard from typing — **does not exist in this codebase**.
- The 7-byte feature report `0x06` on usage page `0xFF04` is never opened.
- No firmware, EEPROM, driver, or persistent keyboard setting is touched.
- The controller refuses to open a collection that does not advertise a
  **19-byte output report `0x13`** on usage page `0xFF02`.
- Streaming is opt-in: GUI confirmation dialog, or CLI `--allow-write`.

---

## Usage

### 1. Identify (read-only, safe)

```powershell
python -m backend.rgb_controller --info
```

Expected:

```
product      : Hydra  10
manufacturer : Compx
VID:PID      : 3554:FA09
interface    : 1
usage page   : 0xFF02 / 0x02
report 0x13  : {'input': 19, 'output': 19, 'feature': 0}
RGB channel  : OK (19-byte output)
```

### 2. Preview packets without sending

```powershell
python -m backend.rgb_controller --dry-run --solid 22d3ee
```

This prints the 6 chunk(s) as hex and sends nothing.

### 3. GUI

```powershell
python gui_qt.py
```

The Qt shell has a top bar with the receiver status dot, three pills
(**Lighting Settings** and **Key Bindings** active; **Trigger Settings**
disabled because the hardware has no adjustable actuation), a theme toggle and
a settings gear.

**Lighting Settings**

1. The board previews the current effect live at about 60 ms.
2. Pick a mode from the backlight grid, then set brightness, speed and colour.
3. Use the HSV wheel, the preset swatches, or the R/G/B fields for an exact colour.
4. **Per-Key**, **Screen Sync** and **Music Sync** are sub-tabs under the board.
5. **Start software control** asks for confirmation; **Stop** and **Return to
   stock lighting** restore the firmware effect.

**Settings**

- **Keyboard & Connection** shows the receiver, report `0x13`, reconnect, and
  frames/chunks/FPS/last-error diagnostics.
- **Configuration Files** saves, loads, renames, deletes, imports and exports
  the existing JSON profiles.
- **Safety & About** repeats the `0x88`-only model and the rollback steps.

**Key Bindings (host-side)**

The Hydra 10 does not store remaps or macros in firmware, so this page runs a
Windows keyboard hook while the app is open:

1. Click a key on the board.
2. Choose **Remap to key**, **Send text**, **Send shortcut** (e.g.
   `Ctrl+Shift+Esc`), **Open app / file**, **Media key** or **Disable key**.
3. Press **Apply binding**, then enable the master switch.

It is deliberately labelled host-side: it works only on this PC, only while
Hydra 10 RGB is running, and nothing is written to the keyboard. Because the
hook matches Windows key codes, a binding also applies to the same key on any
other keyboard plugged into this PC. Elevated apps and some anti-cheat games
ignore injected keys. `Fn` is handled inside the keyboard and cannot be
remapped. Bindings are stored in `bindings.json` next to the app, and the
master switch always starts off after a restart.

The old Tkinter interface is still available as `python legacy/gui.py`.

### 4. First controlled test (only after approval)

```powershell
python -m backend.rgb_controller --allow-write --solid 22d3ee --seconds 3
```

Sends a single solid cyan frame for 3 seconds, then stops. The keyboard's own
lighting should resume within ~1 second.

Animated effects and pacing can be tested without the GUI:

```powershell
python -m backend.rgb_controller --allow-write --effect rainbow --rate fast --seconds 10
```

`--rate` is `safe` (30 FPS USB wired / 60 chunks/s 2.4 GHz) or `fast` (45 FPS USB wired with clean USB control margin / 64 chunks/s 2.4 GHz). Pass `--order RGB` or `--order GRB` if needed for USB Wired colour channel ordering. Only transient live-lighting packets (`0x08` / `0x88`) are transmitted.

---

## Effects

| Effect | Streamed? | Notes |
|---|---|---|
| Off | black frame | board dark while streaming; Stop restores firmware |
| Solid | 1 colour, 6 chunks | ~1 Hz refresh |
| Breathing | 1 colour, 6 chunks | software sine |
| Spectrum | 1 colour, 6 chunks | hue cycles |
| Rainbow | up to 7 colours | 7 chunks, ~8.5 FPS |
| Rainbow wave | up to 7 colours | 7 chunks, ~8.5 FPS |
| Pulse wave | up to 7 colours | 7 chunks, ~8.5 FPS |
| Per-key | distinct colours | click-to-paint, merged to the chunk budget |
| Screen | sampled display | optional, ~7.7 FPS; verified |
| Music | system loopback | optional, ~9.9 FPS; verified |

### Honest limitations

- **No hardware brightness.** The protocol has no brightness byte; brightness
  is applied in software by scaling RGB.
- **No hardware effect selection.** Firmware effects are chosen by a config
  write (`0x04`), which is forbidden here. All effects are host-streamed.
- **USB Wired vs 2.4 GHz throughput.** USB Wired (`258A:010C`) streams single
  520-byte Feature reports at **30 FPS (`safe`) / 45 FPS (`fast`)** with automatic
  `HidD_SetFeature` retry/reopen recovery, enabling fluid animations, Win32 GDI
  Screen Sync, and ~11.6 ms hop Music Sync with a continuous ambient glow floor.
  Over the **2.4 GHz dongle (`3554:FA09`)**, full-board frames must be chunked
  over RF (6–7 chunks/frame, ~64 chunks/s ceiling), limiting animations to **~8–10 FPS**.
- **Software-only disconnect shortcut (`Fn + Esc`).** Configured in Settings →
  Keyboard & connection (`Fn + Esc` single press, `Fn + Esc` double-tap,
  `Ctrl + Alt + Esc`, or Disabled). Typing stays 100% active at all times.
- **Wired colour order setting.** Settings → Keyboard & connection provides a
  live **Wired colour order** (`RGB` default / `GRB` alternate) toggle for
  USB Wired mode.
- **No onboard remapping or macros.** The verified protocol is lighting-only,
  and the Hydra 10 stores no per-key assignments. The Key Bindings page is a
  host-side Windows remapper; it is not a firmware feature and does not follow
  the keyboard to another PC.
- **Backlight sleep is firmware-controlled.** The board turns its lighting off
  after a period with no key presses. Press any key to wake the board;
  `Fn + X` turns lighting off and `Fn + \` turns it on and cycles modes.
- **Bluetooth** is not supported.
---

## Verification procedure

All steps below were completed on 2026-11-30 (see `docs/verification.md`):

1. Receiver detected (`--info`) — **pass**
2. Typing works — **pass**
3. One solid frame sent — **pass**
4. Lighting responds, RGB order correct — **pass**
5. Stop — **pass**
6. Replug / re-enumerate — **pass**
7. Fn lighting keys still work — **pass**
8. Animation + per-key + typing during stream — **pass**

Never run unverified write commands. Do not add new command bytes to
`backend/rgb_controller.py` without a capture and a rollback test.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `No Hydra 10 receiver ... found` | replug dongle; switch board to 2.4 GHz; close vendor software |
| `RGB channel: NOT FOUND` | wrong device/collection; check `--info` |
| Lighting doesn't change | board may be in a firmware effect; try a static colour; confirm `Hydra  10` not `2.4G Mouse` |
| Colours flicker | reduce `max_chunks` / use a solid colour; the radio is saturated |
| Typing glitches | press Stop immediately, replug the receiver |
| GUI won't start | `pip install hidapi PySide6`; run `python -m backend.rgb_controller --info` first |
| Qt GUI blocked by Windows | Smart App Control blocks unsigned exes; use the `.cmd`/`.lnk` launcher |
| Screen/music mode greyed out | `pip install Pillow numpy soundcard` |
| Remap works in some apps but not others | elevated apps and anti-cheat ignore injected keys; close the app to restore normal typing |

---

## Notes

- The frame format and checksum were confirmed against this unit's descriptor
  and on-hardware behaviour; see `docs/protocol_analysis.md` and
  `docs/verification.md`.
- The LED map is documented in `docs/protocol_analysis.md`; LED `0x37` (the `9` key)
  was verified individually.
- No firmware was read or written.
- `tools/snapshot.ps1` writes a local Windows configuration record. It is not a
  firmware backup and the generated folder is excluded from version control.
