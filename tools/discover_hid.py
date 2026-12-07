"""Read-only HID enumeration for the Portronics Hydra 10 investigation.

This script only:
  * enumerates HID interfaces via hidapi (SetupAPI),
  * opens each candidate read-only,
  * reads the HID report descriptor through IOCTL_HID_GET_REPORT_DESCRIPTOR,
  * parses the descriptor into usage pages / usages / report IDs.

It never sends output or feature reports.
"""
import ctypes
import ctypes.wintypes as wt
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

GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
IOCTL_HID_GET_REPORT_DESCRIPTOR = 0x000B0003  # HID_CTL_CODE(0), METHOD_NEITHER

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wt.HANDLE
kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID,
                                 wt.DWORD, wt.DWORD, wt.HANDLE]
kernel32.DeviceIoControl.argtypes = [wt.HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD,
                                     wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD),
                                     wt.LPVOID]
kernel32.CloseHandle.argtypes = [wt.HANDLE]


def read_report_descriptor(path):
    if isinstance(path, (bytes, bytearray)):
        path = bytes(path).decode("utf-8", errors="replace")
    h = kernel32.CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                             None, OPEN_EXISTING, 0, None)
    if h == wt.HANDLE(-1).value:
        return None, ctypes.get_last_error()
    buf = ctypes.create_string_buffer(8192)
    returned = wt.DWORD(0)
    ok = kernel32.DeviceIoControl(h, IOCTL_HID_GET_REPORT_DESCRIPTOR, None, 0,
                                  buf, len(buf), ctypes.byref(returned), None)
    err = ctypes.get_last_error()
    kernel32.CloseHandle(h)
    if not ok:
        return None, err
    return buf.raw[:returned.value], 0


def parse_descriptor(data):
    """Minimal HID report-descriptor parser: collects top-level collections,
    report IDs, input/output/feature report byte lengths and usages."""
    out = {"collections": [], "report_ids": {}, "usages": []}
    i = 0
    stack = []
    usage_page = 0
    report_id = 0
    report_size = 0
    report_count = 0
    while i < len(data):
        prefix = data[i]
        if prefix == 0xFE:  # long item
            size = data[i + 1]
            i += 3 + size
            continue
        size = (0, 1, 2, 4)[prefix & 0x03]
        typ = (prefix >> 2) & 0x03
        tag = (prefix >> 4) & 0x0F
        val = int.from_bytes(data[i + 1:i + 1 + size], "little") if size else 0
        i += 1 + size
        if typ == 1:  # global
            if tag == 0:
                usage_page = val
            elif tag == 7:
                report_size = val
            elif tag == 8:
                report_id = val
            elif tag == 9:
                report_count = val
        elif typ == 2:  # local
            if tag == 0:  # usage
                if size == 4:
                    up, us = val >> 16, val & 0xFFFF
                else:
                    up, us = usage_page, val
                out["usages"].append((up, us))
        elif typ == 0:  # main
            if tag == 10:  # collection
                stack.append({"type": val, "usage": out["usages"][-1] if out["usages"] else None})
                out["collections"].append(stack[-1])
            elif tag == 12:  # end collection
                if stack:
                    stack.pop()
            elif tag in (8, 9, 11):  # input/output/feature
                kind = {8: "input", 9: "output", 11: "feature"}[tag]
                bits = report_size * report_count
                entry = out["report_ids"].setdefault(report_id, {})
                entry[kind] = entry.get(kind, 0) + (bits + 7) // 8
            out["usages"] = []
    return out


def main():
    vid_filter = {0x3554, 0x1EA7}
    devices = [d for d in hid.enumerate() if d.get("vendor_id") in vid_filter]
    devices.sort(key=lambda d: (d["vendor_id"], d["product_id"], d.get("interface_number", -1), d.get("usage_page", 0)))
    report = []
    for d in devices:
        entry = {k: d.get(k) for k in ("path", "vendor_id", "product_id", "product_string",
                                       "manufacturer_string", "serial_number",
                                       "interface_number", "usage_page", "usage",
                                       "release_number")}
        entry["vid_pid"] = f"{d['vendor_id']:04X}:{d['product_id']:04X}"
        desc, err = read_report_descriptor(d["path"])
        if desc:
            entry["report_descriptor_hex"] = desc.hex()
            entry["parsed"] = parse_descriptor(desc)
        else:
            entry["report_descriptor_error"] = err
        report.append(entry)
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    sys.exit(main())
