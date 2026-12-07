# Safety Report — Hydra 10 software RGB control

**Scope:** 2.4 GHz receiver `3554:FA09`, output report `0x13`, command `0x88` only.
**Date:** 2026-11-30

---

## 1. Baseline recorded before any write

| Item | Value |
|---|---|
| Snapshot | `diagnostics/hardware_snapshot_20261130_192655.json` |
| SHA-256 | `1439B8D03E34CEF881704122A53977AD90B41E84BB8BFC567302926E1F3E130F` |
| Registry exports | `registry_*.reg` in `diagnostics/` |
| Receiver | `USB\VID_3554&PID_FA09\5&76907B8&0&11` |
| Driver stack | Microsoft `usbccgp` → `hidusb` → `kbdhid`/`mouhid`, all in-box |
| Driver version | `10.0.26100.10068` (signed, `usb.inf` / `input.inf`) |
| Third-party driver / Zadig | none |
| Firmware image | **none obtained — no firmware backup exists** |

The snapshot is a **configuration snapshot**, not a firmware backup. Restoring it
would only restore Windows registry/PnP state, not keyboard firmware.

---

## 2. What the tool can and cannot do

### Can do

- Open the `0xFF02` collection read-only for identification.
- Send HID **output** report `0x13` with command byte `0x88` (live lighting).
- Compute colours/effects on the host and stream them.
- Stop at any time; no state is written to the keyboard.

### Cannot do (enforced in code)

| Prohibited action | Enforcement |
|---|---|
| Firmware flashing / bootloader | no code, no protocol support |
| EEPROM / flash / config write (`0x04`) | command byte is a module constant; builder asserts `0x88` |
| Feature-set on `0xFF04` (`0x06`) | collection is never opened for writing |
| Unknown HID commands | no generic "send bytes" API; allowlist of one command |
| Driver replacement / Zadig / WinUSB | never touches drivers |
| Persistent keyboard configuration | no persistent command implemented |

`safety_report.md` is not the only guard: `backend/rgb_controller.py` refuses to open a
device whose descriptor does not advertise a 19-byte output report `0x13`, and
every packet is built by a function that hard-codes `0x88`.

---

## 3. Why `0x88` is considered non-persistent

1. **It is the live streaming path**, not a configuration command. It is
   re-sent continuously for animation, or once per second for a static colour.
2. The keyboard's firmware effect repaints over host colours about a second
   after streaming stops — the host frame is an overlay, not stored state.
3. A full 96-slot keyframe must be re-sent every second to keep the firmware
   effect from showing through — the firmware effect is never disabled.
4. The frame has **no acknowledgement, no mode byte, and no readback**. It cannot
   select a persistent mode.
5. The dangerous counterpart, `0x04`, is a *different* command that writes the
   128-byte non-volatile config block. It is not implemented anywhere in this
   project.

**Residual uncertainty:** a power-cycle after a `0x88` frame had not been
explicitly recorded before testing. That is why Phase 6 performs a controlled
stop/replug/Fn test instead of assuming it.

---

## 4. Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Config/EEPROM corruption | **None via this tool** (no `0x04`) | bricked typing, needs reflash | command allowlist; no config code |
| Key-scan starvation (dropped/doubled keys) | Low at 60 chunks/s | typing glitches until replug | budget 60 chunks/s, 13 ms gaps, stop on error |
| Firmware repaint fights colours | Certain (cosmetic) | flicker | 1 s keyframes; static colours look best |
| Wireless drop / receiver reset | Medium | stream stops, board reverts to stock | auto-stop, no retry storm |
| Board stays on last colour after crash | Low | cosmetic | stop/unplug restores firmware effect |
| Wrong device targeted | Low | could write to mouse receiver | hard VID/PID + descriptor match; `1EA7:0066` rejected |

### What would be a red flag

- Keyboard stops typing or repeats keys → **stop immediately**, unplug/replug.
  This is the known symptom of a bad config write. This tool cannot issue one,
  but treat it as a hard stop anyway.
- Lighting freezes on one frame after Stop → unplug/replug receiver.
- Device disappears from Device Manager → replug; Windows re-enumerates.

---

## 5. Approval gate (required before first write)

**Status: approved by the user and completed on 2026-11-30.** Results are in
`verification.md`.

The first write was **one solid colour, one full-board frame (6 chunks)**:

```
report 0x13, command 0x88, total=6, index=0..5, length=0x1E/0x14, checksum
payload: [R,G,B,0x44, 0x01,0x07,0x0D,...,0x5F]   # 68 key indices
```

Frame layout: see `protocol_analysis.md` §3.

Nothing is sent automatically on startup; the GUI opens read-only and the CLI
requires `--allow-write`.

---

## 6. Rollback summary

See `rollback.md`. In short:

1. Stop streaming (button / `Ctrl+C`).
2. Wait ~2 s — the firmware effect resumes.
3. Unplug the receiver, wait 5 s, replug.
4. Confirm typing and Fn lighting controls.
5. If typing is broken: stop, replug, try the wired cable; do **not** run any
   config utility.

No firmware reflash procedure is published for this board, and none is attempted.

---

## 7. Host-side key remapping (not a hardware write)

The Key Bindings page is separate from the lighting safety model:

- It installs a Windows low-level keyboard hook (`WH_KEYBOARD_LL`) only while
  the app is running and only after the user enables the master switch.
- It sends no HID reports. The receiver and command `0x88` are untouched.
- It writes `bindings.json` on the PC; nothing is written to the keyboard.
- The hook is stopped on app exit and the master switch always starts off.
- `Fn` never reaches Windows, so it cannot be remapped.
- Actions are limited to a key, text, a shortcut sequence (modifiers plus one
  key), opening a local app/file, a media key, or disabling the key.
- Injected keys may be ignored by elevated apps and anti-cheat software.

The user can return to normal typing at any time by clearing the master switch
or closing the app.
