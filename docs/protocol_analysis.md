# Protocol Analysis — Hydra 10 over the `3554:FA09` receiver

**Status:** report descriptor verified on this unit (read-only); frame format
**verified on hardware** on 2026-11-30 (solid, per-key, rainbow; see
`verification.md`).

---

## 1. Scope and background

The Hydra 10 exposes **two different transports**, and they must not be mixed:

- **Wired** (`258A:010C`): usage page `0xFF00`, a 520-byte output report. The
  wired path is not used by this project.
- **2.4 GHz receiver** (`3554:FA09`): usage page `0xFF02`, a 19-byte output
  report `0x13`, command `0x88` for live lighting. This is the transport the
  controller targets.

Before any write, the frame layout below was cross-checked against the report
descriptor of this unit and against a known-good frame, then confirmed on the
hardware itself. The dangerous config command `0x04` is deliberately excluded
from the entire codebase.

---

## 2. Verified descriptor facts (this unit)

| Fact | Value |
|---|---|
| RGB collection | interface 1, `MI_01 Col01`, usage page `0xFF02`, usage `0x02` |
| RGB report | report ID `0x13` |
| RGB output width | **19 bytes payload** (20 bytes including report ID) |
| RGB input width | 19 bytes (unused) |
| Feature reports on `0xFF02` | none |
| Decoy collection | `MI_01 Col06`, `0xFF04`, report ID `0x06`, **7-byte feature only** |

The 19-byte output on `0xFF02` is the single fact that makes software control
possible. Its layout matches the frame format used by this receiver.

---

## 3. Frame format (one chunk)

On the wire (20 bytes, HID `SET_REPORT`, output, report `0x13`):

```
offset  size  value
0       1     0x13                 report ID
1       1     0x88                 command family = live lighting
2       1     total_chunks         number of chunks in this message
3       1     chunk_index          0-based
4       1     0x10 + len(part)     biased length (0x1E for a full 14-byte chunk)
5..18   14    payload              zero padded, 14 bytes per chunk
19      1     checksum             (0x13 + sum(bytes 0..18)) & 0xFF
```

`hidapi` call: `dev.write(bytes([0x13]) + chunk19)`.

### Checksum

```python
checksum = (0x13 + sum(chunk19[:18])) & 0xFF
```

Validated against the known-good frame `13 88 01 00 15 00 ff ff 01 37 … e7`:
`0x13+0x88+0x01+0x00+0x15+0x00+0xFF+0xFF+0x01+0x37 = 0x2E7` → `0xE7`. ✔

### Length bias

`0x88` frames use `0x10 + payload_length`. The config family (`0x04`) uses the
**raw** length. Mixing them makes the firmware silently ignore the frame. Our
builder only ever produces `0x88`, so this cannot be confused.

---

## 4. Lighting payload

A sequence of groups:

```
[R, G, B, count, led_index_0 … led_index_{count-1}]
```

Each group paints the listed LEDs one colour. Examples:

| Payload | Meaning |
|---|---|
| `00 ff ff 01 37` | LED `0x37` cyan |
| `00 00 ff 02 24 2a` | LEDs `0x24`, `0x2a` blue |
| `ff 00 00 44 01 07 0d …` | 68 LEDs red (count `0x44` = 68) |

There is no brightness byte and no hardware effect selector on this path.
Brightness, breathing, rainbow, etc. are **computed on the host** and streamed
as colours. That is a property of the vendor's design, not a limitation we add.

---

## 5. Chunking and pacing

- Payload is split every **14 bytes**.
- Chunks of one frame are sent **13 ms apart, start-to-start** (measured vendor
  minimum; sleeping 13 ms *after* each write yields ~15 ms and is slower).
- Measured clean throughput ceiling: **~64 chunks/s**; we budget **60 chunks/s**.
- All 68 keys must be named for a full-board frame: `4 + 68 = 72` bytes → **6 chunks**.
- Adding colours costs 4 bytes per distinct colour, so a 7-colour frame is
  `7*4 + 68 = 96` bytes → 7 chunks.

| Chunks | Frame time at 60 chunks/s | Approx. FPS |
|---|---|---|
| 6 | 100 ms | 10 |
| 7 | 117 ms | 8.5 |
| 8 | 133 ms | 7.5 |
| 10 | 167 ms | 6 |

**The 2.4 GHz link is the bottleneck, not the software.** Wired is ~30 FPS. Over
the receiver a full-board animation is inherently single-digit FPS. The vendor
avoids this by using *firmware* effects selected by a config write — which we
must not do (non-volatile, see §7).

We therefore:
- keep full-board frames at **6–7 chunks**;
- send a static colour once per second (not at 10 FPS);
- reduce distinct colours (quantise) instead of dropping keys.

---

## 6. LED index map (68 keys, 96 matrix slots)

Indices follow the keyboard's matrix layout. Order is column-major with a
6-stride (`Esc=1, 1=7, 2=13 …`). Unmapped slots (0 and 28 others) are held black
in periodic keyframes so the firmware effect cannot flash through.

| Row | Keys → LED indices |
|---|---|
| 0 | Esc 1 · 1 7 · 2 13 · 3 19 · 4 25 · 5 31 · 6 37 · 7 43 · 8 49 · 9 55 · 0 61 · - 67 · = 73 · Backspace 79 · Del 91 |
| 1 | Tab 2 · Q 8 · W 14 · E 20 · R 26 · T 32 · Y 38 · U 44 · I 50 · O 56 · P 62 · [ 68 · ] 74 · \ 80 · Home 92 |
| 2 | Caps 3 · A 9 · S 15 · D 21 · F 27 · G 33 · H 39 · J 45 · K 51 · L 57 · ; 63 · ' 69 · Enter 81 · PgUp 93 |
| 3 | LShift 4 · Z 10 · X 16 · C 22 · V 28 · B 34 · N 40 · M 46 · , 52 · . 58 · / 64 · RShift 82 · Up 88 · PgDn 94 |
| 4 | LCtrl 5 · Win 11 · LAlt 17 · Space 35 · RAlt 53 · Fn 59 · RCtrl 65 · Left 83 · Down 89 · Right 95 |

96 total slots (`0x00`–`0x5F`), 68 physical keys, 28 unmapped.

---

## 7. Persistence and dangerous commands

### `0x88` — live lighting (the only command this project sends)

Evidence that it is a **transient frame**, not stored configuration:

1. It is the streaming path: it is re-sent continuously for animation, and once
   per second for a static colour.
2. While the board is in a firmware effect mode, the firmware repaints over
   host frames about a second after streaming stops — the host frame is an
   overlay, not stored state.
3. A full keyframe must be re-sent every second to stop the keyboard's own
   effect "flashing through" the unmapped slots — the firmware effect is still
   present underneath.
4. No readback, no `5A A5` acknowledgement, no mode change accompanies `0x88`.

Conclusion: stopping `0x88` streaming returns the board to whatever the firmware
was doing (including the Fn-selected effect). This is the rollback mechanism.

### `0x04` — config write (FORBIDDEN)

128-byte config block, non-volatile, chunked into 10 frames. Reports indicate
that writing the wired block through the receiver **stopped the keyboard typing
and required a firmware reflash**. This project has no code path that can emit it.

### Other commands (FORBIDDEN / unused)

| Command | Why |
|---|---|
| `0x06` on `0xFF04` | 7-byte feature **status decoy**; no LED path |
| `0x09` | unknown 37-chunk frames; meaning unverified |
| `0x44`, `0x07`, `0x05` | one-shot startup commands; unexplained |
| wired `0x06` / `0x08` / `0x0A` | different transport; static `0x06` persists and repeated writes blank the board |
| `0x81`, `0x89`, `0x9D`–`0xA2` | firmware-readable command space on wired; write counterparts could write firmware |

---

## 8. What is verified vs. what is not

| Claim | Confidence |
|---|---|
| Receiver is `3554:FA09`, product `Hydra  10` | **Verified** (USB string + PnP) |
| `0xFF02` exposes a 19-byte output report `0x13` | **Verified** (descriptor read on this unit) |
| `0x88` frame layout and checksum | **Verified** against the descriptor, a known-good frame, and on-hardware traffic |
| LED index map | Documented matrix layout; LED `0x37` (the `9` key) confirmed on hardware |
| Frame is non-persistent | **Verified on this unit** (stop → firmware lighting, typing, Fn keys) |
| This unit will light up | **Verified 2026-11-30** |
| Wired `258A:010C` path | **Unverified on this unit** (cable not connected) |
| Music/screen reactive | **Possible in software only**, at ~8–10 FPS; not a firmware feature we can enable |

No firmware was read, dumped, or written. A configuration snapshot is **not** a
firmware backup.
