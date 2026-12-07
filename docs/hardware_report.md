# Hardware Report — Portronics Hydra 10 (2.4 GHz receiver)

**Date:** 2026-11-30
**Machine:** Acer laptop, Windows 11 Home Single Language 10.0.26300 (build 26300)
**Method:** read-only PnP/registry enumeration + read-only HID report-descriptor queries.
No output/feature report has been sent to any device.

---

## 1. Verdict

The 2.4 GHz receiver **is positively identified**:

| Field | Value |
|---|---|
| USB VID | `0x3554` (13652) |
| USB PID | `0xFA09` (64009) |
| Manufacturer string | `Compx` |
| Product string | `Hydra  10` (two spaces) |
| `bcdDevice` | `0x2008` |
| Composite instance | `USB\VID_3554&PID_FA09\5&76907B8&0&11` |
| Port | Port_#0011.Hub_#0001 (root hub `USB\ROOT_HUB30\4&5a8a54&0&0`) |
| Container ID | `{F368239C-CA5D-11F1-84CE-A002A5DC714C}` |
| Driver stack | Microsoft `usbccgp` → `hidusb` → `kbdhid` / `mouhid` / HIDClass |

This is **not** inferred from the product name alone. It is confirmed by the USB
`iProduct` string reported by the device itself, by the HID report descriptor,
and by the fact that the board's typing interface (boot keyboard, usage page
`0x01`/usage `0x06`) is exposed by the same composite device.

### The other wireless device is not the keyboard

| Device | VID:PID | Reported name | Role |
|---|---|---|---|
| Receiver A | `3554:FA09` | `Hydra  10` (Compx) | **Hydra 10 keyboard receiver** |
| Receiver B | `1EA7:0066` | `2.4G Mouse` | separate wireless mouse receiver — **excluded** |

`1EA7:0066` also exposes keyboard/consumer/vendor collections, which is exactly
why name-based matching is unsafe. It is not touched by this project.

### Laptop-internal devices excluded

- Touchpad: `ACPI\PIXA3848` (I2C HID, not USB)
- Internal keyboard: ACPI keyboard stack (no USB instance)
- Intel Bluetooth: `USB\VID_8087&PID_0026`
- Camera: `USB\VID_04F2&PID_B76F`

---

## 2. HID topology of the receiver

Composite device `3554:FA09` exposes **two USB interfaces**:

### Interface 0 — `MI_00` (boot keyboard)

| Property | Value |
|---|---|
| Usage page / usage | `0x01` / `0x06` (Generic Desktop / Keyboard) |
| Driver | `kbdhid` |
| Report descriptor access | denied (`ERROR_ACCESS_DENIED`) — Windows claims it exclusively |
| Purpose | normal typing |

### Interface 1 — `MI_01` (composite)

| Collection | Usage page | Usage | Driver | Report descriptor |
|---|---|---|---|---|
| `Col01` | **`0xFF02`** | `0x02` | HIDClass (vendor-defined) | **36 bytes — RGB channel** |
| `Col02` | `0x0C` | `0x01` | consumer control | not readable (OS-claimed) |
| `Col03` | `0x01` | `0x80` | system control | not readable (OS-claimed) |
| `Col04` | `0x01` | `0x06` | `kbdhid` | not readable (OS-claimed) |
| `Col05` | `0x01` | `0x02` | `mouhid` | not readable (OS-claimed) |
| `Col06` | `0xFF04` | `0x02` | HIDClass (vendor-defined) | **23 bytes — status only** |

`Col01` and `Col06` are separate top-level collections that share interface 1.
Only `Col01` carries a colour pipe.

---

## 3. Verified report descriptors

Read with `HidD_GetReportDescriptor`-equivalent IOCTL (`IOCTL_HID_GET_REPORT_DESCRIPTOR`,
`0x000B0003`, `METHOD_NEITHER`) through a **read-only** handle. Raw bytes:

### `Col01` — usage page `0xFF02` (RGB channel)

```
06 02 FF        Usage Page (0xFF02)
09 02           Usage (0x02)
A1 01           Collection (Application)
85 13             Report ID (0x13)
09 02             Usage (0x02)
15 00             Logical Minimum (0)
26 FF 00          Logical Maximum (255)
75 08             Report Size (8)
95 13             Report Count (19)
81 00             Input (Data,Array,Abs)
09 02             Usage (0x02)
15 00             Logical Minimum (0)
26 FF 00          Logical Maximum (255)
75 08             Report Size (8)
95 13             Report Count (19)
91 00             Output (Data,Array,Abs)
C0              End Collection
```

**Result: report ID `0x13`, 19-byte Input and 19-byte Output, no Feature reports.**
This matches the third-party reverse-engineering exactly (see
`protocol_analysis.md`).

### `Col06` — usage page `0xFF04` (decoy)

```
06 04 FF        Usage Page (0xFF04)
09 02           Usage (0x02)
A1 01           Collection (Application)
85 06             Report ID (0x06)
09 02             Usage (0x02)
15 00             Logical Minimum (0)
26 FF 00          Logical Maximum (255)
75 08             Report Size (8)
95 07             Report Count (7)
B1 02             Feature (Data,Var,Abs)
C0              End Collection
```

**Result: report ID `0x06`, 7-byte Feature only.** This is the documented
"trap": same report ID as the wired protocol, reads a constant
`06 84 02 00 e5 00 46 29 bd`-style status, and drives no LEDs. **Never write to it.**

### Full descriptor hex

| Collection | Hex |
|---|---|
| `0xFF02` | `0602ff0902a10185130902150026ff007508951381000902150026ff00750895139100c0` |
| `0xFF04` | `0604ff0902a10185060902150026ff0075089507b102c0` |

---

## 4. Driver configuration (original state)

| Item | Value |
|---|---|
| USB composite driver | `usbccgp.sys`, Microsoft, `10.0.26100.10068`, `usb.inf`, signed |
| HID driver | `hidusb.sys` / `hidclass.sys` (in-box) |
| Keyboard driver | `kbdhid.sys` (in-box) |
| Mouse driver | `mouhid.sys` (in-box) |
| Third-party driver installed | **none** |
| Zadig / WinUSB / libusb replacement | **none** |
| Device install date | 2026-10-18 |

No driver will be replaced. The project talks to the in-box HID stack only.

---

## 5. What is *not* known yet

| Question | Status |
|---|---|
| Does this exact unit accept the `0x88` lighting frame? | **Yes — verified 2026-11-30** (solid, per-key, rainbow) |
| Is the frame truly volatile on this unit? | **Yes — stop restores firmware lighting; typing and Fn keys confirmed after every test** |
| Wired-mode VID/PID | Docs say `258A:010C`; **not present now**, so unverified on this unit |
| Bluetooth | Not applicable to this receiver |

A successful enumeration is **not** proof of RGB compatibility. The evidence for
protocol compatibility is the report descriptor (`0x13`, 19-byte output on
`0xFF02`) plus a known-good frame; the final proof is the single controlled
write in Phase 6.

---

## 6. Reproduction commands (all read-only)

```powershell
# USB / HID devices
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\*' }

# Receiver identity
Get-PnpDeviceProperty -InstanceId 'USB\VID_3554&PID_FA09\5&76907B8&0&11' |
  Where-Object { $_.KeyName -match 'BusReportedDeviceDesc|Manufacturer|Service' }

# HID usage pages
Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Enum\HID\VID_3554&PID_FA09*' -Recurse |
  ForEach-Object { Get-ItemProperty $_.PSPath }

# Report descriptor + parsed capabilities
python tools\discover_hid.py
python tools\dump_descriptor.py

# Configuration snapshot (JSON + .reg exports)
powershell -ExecutionPolicy Bypass -File tools\snapshot.ps1
```

Snapshot files live in `diagnostics/`. They are a **configuration snapshot, not a
firmware backup**.
