"""Read-only: dump HID report descriptors for the Hydra 10 receiver collections."""
import json
import os
from pathlib import Path
import sys

for _dll_dir in (
    Path(__file__).resolve().parent.parent,
    Path(__file__).resolve().parent.parent.parent,
):
    if sys.platform == "win32" and _dll_dir.is_dir():
        os.environ["PATH"] = f"{_dll_dir}{os.pathsep}{os.environ.get('PATH', '')}"
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(_dll_dir))

import hid

TARGET = (0x3554, 0xFA09)


def parse(data: bytes):
    out = {"top_level": [], "reports": {}}
    i = 0
    usage_page = 0
    report_id = 0
    rsize = 0
    rcount = 0
    stack = []
    while i < len(data):
        p = data[i]
        if p == 0xFE:
            n = data[i + 1]
            i += 3 + n
            continue
        n = (0, 1, 2, 4)[p & 3]
        typ = (p >> 2) & 3
        tag = (p >> 4) & 0xF
        v = int.from_bytes(data[i + 1:i + 1 + n], "little") if n else 0
        i += 1 + n
        if typ == 1:
            if tag == 0:
                usage_page = v
            elif tag == 7:
                rsize = v
            elif tag == 8:
                report_id = v
            elif tag == 9:
                rcount = v
        elif typ == 2:
            if tag == 0:
                stack.append(("usage", (v >> 16, v & 0xFFFF) if n == 4 else (usage_page, v)))
        elif typ == 0:
            if tag == 10:
                out["top_level"].append({
                    "type": v,
                    "usage": stack[-1][1] if stack else None,
                })
            elif tag == 12:
                if stack:
                    stack.pop()
            elif tag in (8, 9, 11):
                kind = {8: "input", 9: "output", 11: "feature"}[tag]
                bits = rsize * rcount
                e = out["reports"].setdefault(str(report_id), {"page": usage_page, "input": 0, "output": 0, "feature": 0})
                e[kind] += (bits + 7) // 8
            if tag in (8, 9, 10, 11, 12):
                stack = []
        # locals reset after any main item (already cleared above for main)
        if typ == 0 and tag not in (10,):
            stack = []
    return out


result = []
for d in hid.enumerate(TARGET[0], TARGET[1]):
    if d.get("usage_page", 0) < 0xFF00:
        continue
    path = d["path"]
    entry = {"path": path, "interface": d["interface_number"],
             "usage_page": hex(d["usage_page"]), "usage": hex(d["usage"]) if d.get("usage") else None}
    try:
        if hasattr(hid, "device"):
            dev = hid.device()
            dev.open_path(path)
        else:
            dev = hid.Device(path=path.encode("utf-8") if isinstance(path, str) else path)
        desc = bytes(dev.get_report_descriptor())
        dev.close()
        entry["descriptor_len"] = len(desc)
        entry["descriptor_hex"] = desc.hex()
        entry["parsed"] = parse(desc)
    except Exception as e:
        entry["error"] = repr(e)
    result.append(entry)

print(json.dumps(result, indent=2, default=str))
