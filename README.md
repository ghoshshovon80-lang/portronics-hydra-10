# Portronics Hydra 10 RGB Studio (`v2.2.0`)

Modern desktop RGB lighting, sync, and automation suite for the **Portronics Hydra 10** 65% mechanical gaming keyboard — supporting both **USB Wired (`258A:010C`, cmd `0x08`)** and **2.4 GHz Wireless (`3554:FA09`, cmd `0x88`)** modes with zero persistent EEPROM writes.

<p align="center">
  <img src="assets/dashboard_preview.png" alt="Portronics Hydra 10 RGB Studio Dashboard" width="960" />
</p>

> **Safety First:** Neither transport implements non-volatile config command `0x04` or touches firmware/EEPROM — stop software RGB (or press `Fn + Esc`) and your keyboard's onboard lighting resumes automatically. See [`docs/verification.md`](docs/verification.md).

---

## Key Features (`v2.2.0`)

* **Flagship Matte-Dark Studio UI:** Deep `#0F1115` matte dark interface with elevated `#171A21` cards, `#272C37` borders, crisp vector keyboard canvas, dynamic UI accent synchronization with your active RGB color, and optional light theme.
* **Pixel Art & Shape Studio *(NEW in v2.2.0)*:**
  * **Interactive Virtual Keyboard Canvas:** Custom-painted 68-key Hydra 10 matrix painter with **Brush** (click & drag), **Eraser** (or right-click any key), **Fill Bucket** / **Fill Background**, **Eyedropper**, **Undo / Redo**, **Clear Grid**, quick palette swatches, custom Hex/RGB pickers for foreground & background, and **Live Preview** streaming over HID.
  * **19 Built-In Preset Shapes (1-Click Apply):** *Love & Emojis* (**Heart**, **Broken Heart**, **Smiley Face**, **Wink Face**, **Angry Face**), *Pop & Gaming* (**Avengers**, **Batman**, **Pokéball**, **Crosshair**, **Space Invader**), and *Symbols & Text* (**Arrows**, **Music Note**, **Power Icon**, **Lightning Bolt**, **Checkmark**, **`HI`**, **`GG`**, **`OK`**, **`LOVE`**).
  * **Animation & Playback Engine:** **Static**, **Heartbeat Pulse** (double-beat lub-dub on foreground over steady background), **Reveal Transition** (wipe BG LTR → fade in FG), **Frame-by-Frame Loop (Mini GIF, 1–4 keyframes)** with Add/Duplicate/Delete + FPS slider, and **Scroll Text** rendered across rows 0–3 for crisp legibility above the 6.25u Spacebar.
  * **Save, Share & Image Import:** Save/load/delete custom shapes as `.json`, **Import / Export JSON**, and **Import Image (`PNG`/`JPG`/`BMP`/`WEBP`)** downsampled to the 68-key LED matrix. Automatically engages **Always-Wake** (`IdleMonitor` suppression) while active.
* **14 Real-Time Lighting Effects:**
  * *Static & Gradients:* **Solid**, **Dual-Tone Gradient** (`LTR`/`RTL`), **Per-Key Paint** (click-to-paint + undo/clear), **Pixel Art Studio**
  * *Dynamic Waves:* **Breathing** (customizable min/max depth & Sine/Ease/Triangle curves), **Pulse**, **Color Cycle (Spectrum)**, **Rainbow Flow**, **Rainbow Wave**
  * *Interactive & Telemetry:* **Reactive Typing** (Wave Ripple, Typing Heatmap, Key Spark via passive non-blocking hook), **System Temp / Load Monitor** (Cyan → Green → Amber → Red + number-row load bar)
* **Sync Studio (Screen Ambilight & Always-Wake Music Visualizer):**
  * **Screen Sync:** Low-latency Win32 GDI `StretchBlt` capture with selectable screen zones (`Full`, `Center`, `Bottom`, `Top`), FPS cap (`5–60`), saturation boost, and transition smoothing.
  * **Music Sync (WASAPI Loopback):** 2048-point logarithmic-bin FFT bass/mid/treble separation with Automatic Gain Control (AGC), 10 vivid palettes (**Full Rainbow Spectrum**, **Bass Fire / Lava**, **Cyberpunk / Synthwave**, **Ocean Aurora**, **Sunset Glow**, **Emerald Matrix / Toxic**, **RGB Frequency Split**, **Monochrome Beat Pulse**, **Custom 3-Stop Picker**, and **Base Color Sync**), keep-alive ambient shimmer floor during pauses, and **Always-Wake** suppression (automatically pauses software idle sleep while Music Sync is active and guards against empty/NaN WASAPI loopback buffers).
* **Circular Reset & Refresh Controls:** Polished circular Reset-to-Default (`360°` spin animation + `"Reset!"` confirmation) and browser-style Refresh buttons across Sync Studio, Settings, and the sidebar device card to restore defaults or re-initialize HID handles, audio loopback endpoints, and screen capture on the fly.
* **Per-App Auto-Profile Switching:** Automatically detects the active foreground `.exe` (games, emulators, editors, browsers) and switches to a linked `.json` profile, reverting to your default fallback profile when minimized or closed.
* **Software Idle Sleep & Auto-Dim Timer:** Uses Windows `GetLastInputInfo` to dim (`15%`) or turn off (`0%`) RGB after inactivity and wakes immediately on input (automatically paused during active Music Sync).
* **Host-Side Macros & Keybinds:** Non-invasive Windows key remapper, text macros, shortcut presets, app launcher, and media key bindings (`bindings.json`, starts disabled after restart for safety).
* **Hybrid DIB+PNG Windows Icon & Single-Instance Tray:** Crisp multi-size icon (`16×16`–`128×128` DIB + `256×256` PNG), explicit `AppUserModelID` taskbar grouping, single-instance focus lock, quick profile switching from the tray menu, and a non-blocking **GitHub Releases Update Checker**.

---

## Quick Start (End-Users — No Python Required)

1. Download **`PortronicsHydra10.exe`** (or **`PortronicsHydra10-Setup.exe`**) from the [GitHub Releases](https://github.com/ghoshshovon80-lang/portronics-hydra-10/releases) page.
2. Connect your Hydra 10 via **USB-C cable (Wired mode)** or plug in the **2.4 GHz USB receiver** (Bluetooth is not supported).
3. Double-click **`PortronicsHydra10.exe`**:
   * **Single-Instance & System Tray:** Re-launching focuses the running window instead of spawning duplicates. Minimizing or closing (`✕`) keeps lighting, auto-switching, and keybinds running in the system tray.
   * **Seamless Wired ↔ 2.4 GHz Auto-Switch:** Automatically detects `258A:010C` (USB Wired, 30–45 FPS) and `3554:FA09` (2.4 GHz Dongle, ~8–10 FPS) hot-plug transitions and recovers from transient `HidD_SetFeature` errors.
   * **Safety Release Hotkey (`Fn + Esc`):** Releases software RGB control immediately without interrupting typing (also available as `Ctrl + Alt + Esc` or from the system tray).

---

## Running & Building From Source

### Requirements
* Windows 10 / 11
* Python 3.12+ (tested on Python 3.15.2 with `hid` + `hidapi.dll` and `PySide6`)

```powershell
python -m pip install -r requirements.txt
python gui_qt.py
```

*(Console-free launcher: double-click `launchers\Launch Hydra 10 RGB.cmd`.)*

### Build Standalone `PortronicsHydra10.exe`
```powershell
.\launchers\build_exe.bat
```
Or manually:
```powershell
python -m pip install pyinstaller
python tools\generate_icon.py
python -m PyInstaller --noconfirm --clean PortronicsHydra10.spec
```
Output executable: `dist\PortronicsHydra10.exe`.

To create/refresh the Desktop shortcut and Windows icon cache:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\create_shortcut.ps1 -Desktop
powershell -NoProfile -ExecutionPolicy Bypass -File tools\refresh_icon_cache.ps1
```
*(Compile `installer\PortronicsHydra10.iss` with Inno Setup 6+ to build `PortronicsHydra10-Setup.exe`.)*

---

## Project Layout

| Path | Purpose |
|---|---|
| `gui_qt.py` | PySide6 entry point (`--minimized`, single-instance IPC, `AppUserModelID`) |
| `PortronicsHydra10.spec` | PyInstaller one-file build spec |
| `backend/rgb_controller.py` | Dual-mode HID controller (`0x08` / `0x88`), 14-effect engine & CLI |
| `hydra_ui/main_window.py` | Left-sidebar Studio shell, hot-plug watcher & system tray |
| `hydra_ui/pixel_art.py` | Pixel Art engine, 19 presets, 4-row font, animations, JSON & image import |
| `hydra_ui/widgets/pixel_canvas.py` | Interactive 68-key painter canvas & miniature preset thumbnails |
| `hydra_ui/pages/` | Dashboard, Lighting, Sync Studio, Pixel Art Studio, Keybinds, Profiles & Auto, Settings |
| `hydra_ui/extras.py` | Win32 GDI Screen Sync & hardened WASAPI loopback Music Sync |
| `hydra_ui/automation.py` | Foreground app monitor, Always-Wake `IdleMonitor`, SysMon, reactive watcher |
| `hydra_ui/config.py` & `profiles.py` | Persistent `settings.json`, Windows Startup registry & `.json` profiles |
| `hydra_ui/updater.py` | Non-blocking GitHub Releases update checker |
| `assets/` | Hybrid DIB+PNG `.ico` icons and `dashboard_preview.png` |
| `tools/` | `generate_icon.py`, `create_shortcut.ps1`, `refresh_icon_cache.ps1`, HID tools |
| `installer/PortronicsHydra10.iss` | Inno Setup 6+ installer script (`v2.2.0`) |
| `docs/` | Hardware, protocol, safety, rollback, and verification documentation |

---

## CLI Usage (Read-Only by Default)

```powershell
# Identify connected Hydra 10 HID interfaces (read-only)
python -m backend.rgb_controller --info

# Preview packets without sending
python -m backend.rgb_controller --dry-run --solid 22d3ee

# Stream an effect for 10 seconds (explicit write opt-in)
python -m backend.rgb_controller --allow-write --effect rainbow_wave --rate safe --seconds 10
```

---

## Protocol & Hardware Notes
* **USB Wired (`258A:010C`):** Streams 520-byte transient Feature report `0x06` (`0xFF00`) with command `0x08` at **30 FPS (`safe`) / 45 FPS (`fast`)**.
* **2.4 GHz Receiver (`3554:FA09`):** Streams 19-byte Output report `0x13` (`0xFF02`) with command `0x88` at **60–64 chunks/s (~8–10 FPS)**.
* **Firmware Sleep vs. Always-Wake Music Sync:** Software idle dim/sleep (`IdleMonitor`) is automatically paused while Music Sync is active; the keyboard's hardware timer can still be woken by any keypress or `Fn + \`.
* **Safety Rule:** Non-volatile config command `0x04` is never implemented or transmitted anywhere in this codebase.
