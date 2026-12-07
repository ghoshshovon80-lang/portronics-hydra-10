# Verification Log — Hydra 10, `3554:FA09`

**Date:** 2026-11-30
**Firmware:** not read, not written. Only command `0x88` on output report `0x13`.

> Commands below were run before the source was grouped into folders. The
> backend is now `backend/rgb_controller.py`; the equivalent invocation is
> `python -m backend.rgb_controller ...`.

---

## Environment

| Item | Value |
|---|---|
| Receiver | `USB\VID_3554&PID_FA09\5&76907B8&0&11` |
| Product / manufacturer | `Hydra  10` / `Compx` |
| RGB collection | interface 1, usage page `0xFF02`, report `0x13`, 19-byte output |
| Driver | Microsoft in-box HID stack (`usbccgp`/`hidusb`), unchanged |
| Python | 3.12.10, `hidapi` 0.15.0 |

---

## Test 1 — solid colour (RGB order)

Command (approved):

```powershell
python rgb_controller.py --allow-write --solid 22d3ee --seconds 8
```

Then a red → green → blue sweep, 3 s each, via the same `0x88` path.

| Result | Value |
|---|---|
| Frames / chunks accepted | 12 frames, 76 chunks (sweep) |
| HID write errors | none |
| Observed | **red → green → blue, in the correct order** |
| Typing after stop | normal |
| Fn lighting after stop | normal |

This confirms:
- the receiver accepts the 19-byte `0x13` output frames;
- channel order is plain **R, G, B**;
- the frame is an overlay: stopping restores the firmware effect.

---

## Test 2 — per-key mapping

Command: stream `per_key` with only LED `0x37` cyan, all other keys black, 6 s.

| Result | Value |
|---|---|
| Frames / chunks | 7 frames, 44 chunks |
| Errors | none |
| Observed | **only the `9` key lit cyan** |

This confirms the 68-key LED map and single-key grouping.

---

## Test 3 — animation

Command: `rainbow`, 12 s, speed 60, brightness 100.

| Result | Value |
|---|---|
| Frames | 102 in 12 s → **8.5 FPS** |
| Chunks | 723 → **60.2 chunks/s** (budget 60) |
| Errors | none |
| Observed | rainbow animated across the board |
| Typing during stream | reliable, no dropped or doubled keys |

This matches the predicted 2.4 GHz ceiling (6–7 chunks per frame, ~8.5 FPS)
and confirms the pacing is gentle enough for the key-scan loop.

---

## Test 4 — screen sync

Command: `python tools/reactive_test.py screen`

A fullscreen pattern of five horizontal bands (red, green, blue, yellow,
magenta) was displayed for 10 s while the display was sampled into key colours.

| Result | Value |
|---|---|
| Frames / chunks | 77 frames, 545 chunks (7.7 FPS, 54.5 chunks/s) |
| Errors | none |
| Observed | **keyboard rows mirrored the bands top to bottom** |

Screen sampling adds a little overhead versus the 8.5 FPS pure animation, as
expected. No screen content was stored or transmitted.

---

## Test 5 — music reactive

Command: `python tools/reactive_test.py music`

A 16 s tone sequence played through the default speaker (110 Hz, 700 Hz,
5 kHz, silence; 4 s each) while system-audio loopback was analysed locally.

| Time | Band | Measured |
|---|---|---|
| 0–4 s | bass | `bass=1.00 mid=0.02 treble=0.00` |
| 4–8 s | mid | `bass=0.01 mid=0.66 treble=0.01` |
| 8–12 s | treble | `bass=0.00 mid=0.00 treble=0.96` |
| 12–16 s | silence | all zero |

| Result | Value |
|---|---|
| Frames / chunks | 159 frames, 964 chunks (9.9 FPS, 60.2 chunks/s) |
| Errors | none (benign loopback "data discontinuity" warnings) |
| Observed | **red → green → blue → dark**, matching the tones |

Audio was analysed in memory only. No recording was written to disk; the test
WAV is generated locally and deleted afterwards.

---

## Link note

During the session the receiver dropped off USB once (before the screen test)
and was recovered by unplugging/replugging it. It re-enumerated with the same
descriptor and all subsequent tests passed. This is normal 2.4 GHz behaviour,
not a firmware change.

---

## Rollback check

After each test:

1. Software stopped.
2. Firmware lighting resumed.
3. Typing normal.
4. Fn lighting keys still change the stock effect.
5. Receiver still enumerates as `3554:FA09` with report `0x13` intact.

**Rollback verified.** No persistent change was made.

---

## Approval record

The user explicitly approved the first write ("Approve cyan test frame") before
any output report was sent. The first transmitted frame was the 6-chunk solid
`#22d3ee` frame documented in `safety_report.md`.

## Not yet verified

| Item | Status |
|---|---|
| Wired `258A:010C` path | not tested (cable not connected) |
| BIOS/reboot persistence | not applicable — `0x88` is non-persistent |

Screen and music modes were verified on 2026-11-30 (Tests 4 and 5).

---

## Qt GUI verification — 2026-12-04

Environment: Python 3.12.10, PySide6 6.12.1, receiver present.

| Check | Result |
|---|---|
| Qt source GUI launches (`gui_qt.py`) and stays running | **pass** |
| Receiver discovery + status dot + `report 0x13` label | **pass** |
| 68-key board renders and previews `EffectEngine` colours at ~60 ms | **pass** |
| Effect switch (solid → rainbow → screen → solid) updates state and mode highlight | **pass** |
| Keyboard click selects a key | **pass** |
| Per-key paint-all / undo / clear (68 keys) | **pass** |
| Profile save → JSON schema → load round-trip, then delete | **pass** |
| Receiver-missing banner and recovery | **pass** |
| Settings navigation, frames/chunks/FPS status strip | **pass** |
| Start/Stop wiring with a fake controller (no HID output) | **pass** |
| Dark/light theme round-trip | **pass** |
| Confirmation dialog renders the `0x88` safety/rollback text | **pass** |
| PyInstaller one-file build (`dist/Hydra10RGB.exe`, 63.7 MB) | **pass** |
| Running that exe on this PC | **blocked by Smart App Control** (unsigned executable policy) |

No HID output report was sent during the GUI-only tests. Hardware behaviour
remains the 2026-11-30 record above; the GUI uses the same `HydraController`
and `0x88` frame builder unchanged.

---

## Source layout refactor — 2026-12-04

Files were grouped into `backend/`, `hydra_ui/`, `docs/`, `assets/`,
`launchers/`, `legacy/` and `tools/`; `gui_qt.py` stays at the root as the
entry point. The backend code itself is byte-for-byte unchanged.

| Check | Result |
|---|---|
| `python -m backend.rgb_controller --info` (read-only) | **pass** — receiver and report `0x13` found |
| `python -m backend.rgb_controller --dry-run --solid 22d3ee` | **pass** — 6 chunks, nothing sent |
| `hydra_ui` imports `from backend import rgb_controller as core` | **pass** |
| Offscreen GUI smoke test + discovery | **pass** |
| Effects, keyboard select, per-key paint/undo, profile round-trip | **pass** |
| Settings navigation, stats, theme toggle, fake-controller start/stop | **pass** |
| `launchers/Launch Hydra 10 RGB.cmd` starts `gui_qt.py` | **pass** |
| Desktop/project shortcuts updated to `assets/hydra10.ico` | **pass** |
| Legacy `legacy/gui.py` imports the backend | **pass** |
| PyInstaller one-file rebuild with `--add-data "assets;assets"` | **pass** (63.7 MB) |

No HID output was sent during the refactor checks.

---

## Frame-rate tuning — 2026-12-04

The 2.4 GHz receiver, not the host, is the limit. A full-board frame is 6–7
chunks (68 index bytes plus 4 bytes per colour group) and the previously
measured clean ceiling is ~64 chunks/s.

Host-side pacing test with a fake HID writer (no hardware output):

| Profile | Chunks/s | Rainbow (7 chunks) | Solid (6 chunks) |
|---|---|---|---|
| `safe` (default) | 60 | 8.7 FPS | ~10.0 FPS |
| `fast` | 64 | 9.3 FPS | ~10.7 FPS |

Changes made:

- `HydraController(info, rate=...)` and `set_rate()` select the pacing profile;
  the frame builder and command `0x88` are unchanged.
- CLI: `--rate safe|fast` and `--effect <name>` for animated tests.
- Settings → Keyboard & Connection exposes the same two profiles.
- Keyboard preview timer raised from 60 ms to 33 ms (30 FPS); this only affects
  the on-screen animation, not the receiver.

**Not yet hardware-verified:** the `fast` profile and `--effect` CLI path have
only been exercised against a fake writer. A visual on-hardware check (rainbow,
10 s) is still required before recommending `fast` over `safe`. No HID output
was sent for this section.

---

## Host-side Key Bindings — 2026-12-04

The Hydra 10 stores no remaps; this is a Windows keyboard hook, not a firmware
feature. Tests used the real GUI with no HID output.

| Check | Result |
|---|---|
| Key Bindings pill opens page 2; Lighting/Settings navigation still works | **pass** |
| Board click selects a key and loads its existing binding | **pass** |
| Apply / remove / clear binding updates `bindings.json` | **pass** |
| Bindings survive a new page instance | **pass** |
| Master switch installs and removes `WH_KEYBOARD_LL` (twice) | **pass** |
| Closing the app while the hook is active stops it | **pass** |
| `Fn` is rejected as non-remappable | **pass** |
| Text, key, shortcut, launch, media and disable action types are available | **pass** |
| Shortcut parser accepts `Ctrl+Shift+Esc`, `Win+R`, `Ctrl+F5`, `Alt+Tab`, `F5` | **pass** |
| Shortcut parser rejects empty, unknown-key and modifier-only strings | **pass** |
| Dark/light theme applies to the page | **pass** |
| Only the visible keyboard preview animates (hidden page timer stops) | **pass** |
| Fake-controller Start/Stop still works with the page present | **pass** |
| Real typing with a binding active | **not yet tested** (needs a manual keypress) |

No HID report was sent during these checks. The hook is stopped on app exit and
the master switch starts off after every restart.

---

## Backlight sleep / keep-awake test — 2026-12-04

Question: does continuous `0x88` lighting traffic reset the keyboard's idle
timer? Test: `hydra_sleep_test.py` streamed breathing frames at the `safe`
profile (60 chunks/s) for a planned 15 minutes. Only command `0x88` was sent.

| Time | Frames | Chunks | Error |
|---|---|---|---|
| 30 s | 295 | 1,791 | none |
| 300 s | 2,951 | 17,906 | none |
| 570 s | 5,612 | 34,046 | none |
| 780 s | 7,681 | 46,599 | none |

At roughly 9.5 minutes the user observed that the **lighting had turned off
while frames were still being sent** (the log shows clean writes before and
after that point). The host then suspended at ~13 minutes; the loop resumed
~104 minutes later and the final write failed with `short HID write: -1 bytes`.

**Conclusion:** the idle/backlight timer is inside the keyboard firmware. It is
not reset by `0x88` traffic, so a host-side keep-awake cannot extend it. Any
keypress wakes the board; `Fn + X` turns lighting off and `Fn + \` turns it on
and cycles modes. No setting was written to the keyboard, and the stream was
stopped normally.

The dashboard now shows this honestly:

| Check | Result |
|---|---|
| Lighting page shows a "Backlight sleep" card with a disabled "Firmware default — not adjustable" field | **pass** |
| Card explains the firmware timer and the wake behaviour | **pass** |
| Start/Stop stay pinned below the scroll area at 1280×800 and 1100×700 | **pass** |
| Hidden preview boards stop their 30 FPS timer | **pass** |

---

## Python 3.15 / `hidapi.dll` compatibility & 2.4 GHz verification — 2026-12-07

Environment: Windows 11, Python 3.15.2, `hid` (`1.0.9`) + 64-bit `hidapi.dll`
(official `libusb/hidapi` release), `PySide6` (`6.12.1`), `Pillow` (`13.0.0`),
`numpy` (`2.5.5`), `soundcard` (`0.4.6`).

- Registered project root DLL search paths and added `_HidDeviceCompat` in
  `backend/rgb_controller.py` (plus DLL path setup in `tools/discover_hid.py`
  and `tools/dump_descriptor.py`) so `hid.Device` matches `cython-hidapi`'s
  `hid.device()` interface without modifying the `0x88`-only protocol or safety
  checks.
- Verified `--dry-run --solid 22d3ee` (6 chunks, 120 bytes) and offscreen
  `MainWindow` startup.
- User-verified live hardware control and PySide6 GUI operation in **2.4 GHz
  receiver mode (`VID:PID 3554:FA09`)**.

---

## Single-instance lock, hot-plug & latency optimizations — 2026-12-07

- **Single-instance lock & system tray (`2026-12-07`):** Verified in offscreen
  Qt testing and compiled `dist/PortronicsHydra10.exe` runs that a second launch
  signals the running `QLocalServer` and focuses the existing `MainWindow`.
- **Dual-mode USB Wired (`258A:010C`) + 2.4 GHz (`3554:FA09`) (`2026-12-07`):**
  - `--info` detected `258A:010C` (`MI_01&Col06`, `0xFF00`, Feature `0x06` = 519B payload / 520B report) safely alongside `3554:FA09` (`0xFF02`, Output `0x13` = 19B).
  - `--dry-run --solid 22d3ee` verified both `2.4 GHz` (`0x88`, 6 chunks, 120 bytes) and `USB Wired` (`0x06 0x08 0x00 0x00 0x01 0x00 0x7a 0x01`, 520B Feature report).
  - Live USB Wired `0x08` tests on hardware:
    - `--allow-write --solid 22d3ee --seconds 0.5`: `frames=1 packets_or_chunks=1`, clean stop.
    - `--allow-write --effect rainbow_wave --rate fast --seconds 1.0`: `frames=59 packets_or_chunks=59` (**59 FPS measured**), clean stop.
  - Strictly transient `0x08` (wired) and `0x88` (2.4 GHz) only; non-volatile config `0x04` remains unimplemented and forbidden.
- **Sync & rendering optimizations (`2026-12-07`):**
  - Enabled 1 ms Windows multimedia timer resolution (`winmm.timeBeginPeriod(1)`) and `ES_CONTINUOUS | ES_SYSTEM_REQUIRED` during streaming so host/USB sleep never interrupts Screen or Music sync.
  - Added Win32 GDI `StretchBlt` into reusable `36×10` DIBSection (`_Win32ScreenGrabber`, `gdi_active=True`, 68 key samples, ~15.95 ms/grab warm) with Pillow fallback.
  - Upgraded `AudioReactive` to 512-sample (~11.6 ms) blocks feeding a 1024-sample sliding Hann ring buffer with adaptive decaying peak gain, beat transient boost, resilient WASAPI loopback reconnect, and a continuous 14% ambient glow floor during silent pauses (`(5, 30, 33)` at brightness 100%).
  - Benchmarked `EffectEngine` (`rainbow_wave`): 60 frames in 3.17 ms (`0.053 ms/frame`).
- **USB Wired stability (`0x0000001F` recovery) & `Fn + Esc` disconnect (`2026-12-07`):**
  - Tuned wired `fast` profile to 45 FPS with a 4 ms post-write USB control settle gap and automatic handle reopen/recovery (`_reopen()`):
    - Simulated two consecutive `HidD_SetFeature (0x0000001F)` errors in `HydraController.send_wired_frame`: recovered cleanly (`recoveries=2, calls=3`).
    - Live hardware 2-second 45 FPS wired `rainbow_wave` stream: `frames=89 packets_or_chunks=89`, zero errors, clean stop.
  - Added passive read-only `WH_KEYBOARD_LL` hotkey listener (`hydra_ui/hotkeys.py`) matching `Fn + Esc` (`VK_OEM_3`), hardware `Fn + Esc`, and `Ctrl + Alt + Esc` identically across Wired & 2.4 GHz without blocking typing, verified in unit & offscreen `MainWindow` integration tests.



