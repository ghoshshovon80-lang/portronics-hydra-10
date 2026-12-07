# Rollback and Recovery — Hydra 10

This procedure assumes the project only ever sent command `0x88` (live lighting)
on output report `0x13`. It never writes config, EEPROM, flash, or firmware.

---

## Normal rollback (expected result: stock lighting returns)

1. **Stop software control**
   - GUI: click **Stop**.
   - CLI: `Ctrl+C`, or let `--seconds N` expire.
2. **Wait 2 seconds.**
   The keyboard's own firmware effect repaints over the last host frame. This is
   the normal, documented behaviour of the receiver.
3. **Verify the board is back under firmware control**
   - Press the Fn lighting keys (the same ones you used before this project).
   - Effect/brightness should change as stock.
4. **Optional hard reset of the link**
   - Unplug the 2.4 GHz receiver.
   - Wait 5 seconds.
   - Replug it.
   - Windows re-enumerates `3554:FA09`; the keyboard reconnects.
5. **Confirm typing** in Notepad: letters, modifiers, Fn combos.

Expected state: identical to before. No persistent setting was changed.

---

## If the lighting looks stuck

1. Stop the app completely (close the GUI; check Task Manager for `python.exe`).
2. Unplug/replug the receiver.
3. Press an Fn lighting key.
4. If still stuck, power-cycle the keyboard (switch off/on, or remove power).

A stuck colour is cosmetic. It does not indicate storage was written.

---

## If typing breaks (hard stop)

This is the symptom associated with a **config write** (`0x04`), which this tool
cannot send. If it happens anyway:

1. **Stop the app immediately.** Do not reconnect.
2. Unplug the receiver. Wait 10 seconds. Replug.
3. Test typing. If normal, the link recovered.
4. If still broken:
   - Connect the keyboard by USB cable (wired mode) and test typing.
   - Do **not** run any config/EEPROM utility, vendor updater, or third-party
     flasher.
   - Contact Portronics support. There is no public firmware image or reflash
     procedure for this board, and this project will not attempt one.

---

## What NOT to do

- Do not send command `0x04` "to fix" anything.
- Do not write the 7-byte feature report `0x06` on `0xFF04`.
- Do not probe unknown command bytes.
- Do not flash firmware or enter a bootloader.
- Do not install Zadig/WinUSB or replace the HID driver.
- Do not restore the `.reg` snapshot as a "firmware restore" — it is only Windows
  PnP configuration.

---

## Verification checklist after rollback

| Check | Expected |
|---|---|
| Receiver present | `USB\VID_3554&PID_FA09` in Device Manager |
| Typing | normal, no dropped/doubled keys |
| Fn lighting | cycles/changes as before |
| Fn media/volume | works |
| Reboot | lighting returns to stock setting |

If all five pass, the session was fully reversible.
