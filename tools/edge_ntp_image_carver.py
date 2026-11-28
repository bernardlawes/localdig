#!/usr/bin/env python3
"""
edge_ntp_image_carver.py

Finds and extracts complete JPEG / PNG / WebP images stored anywhere inside a
Microsoft Edge profile folder (HTTP cache, Service Worker CacheStorage, and
other on-disk stores), then lists them sorted by resolution so you can pick
out the New Tab page background.

It does NOT depend on any guess about Edge's internal file names or cache
format: it scans raw bytes for image signatures and parses each image's
structure to find exactly where it ends, so the output files are the original
bytes, not re-encoded copies.

Usage (Windows, PowerShell or cmd):
    python edge_ntp_image_carver.py
    python edge_ntp_image_carver.py --profile "Profile 1" --since-hours 48
    python edge_ntp_image_carver.py --root "D:\\some\\copied\\profile" --min-width 1600

Tip: close Edge first (or copy the profile folder) if you see many
"permission denied" lines; Edge holds some cache files open.

Output: a folder of extracted images named
    <width>x<height>_<sha8>.<ext>
plus report.csv (source file, offset, size, dimensions, file timestamp).
"""

import argparse
import csv
import datetime as dt
import hashlib
import os
import struct
import sys

JPEG_SOI = b"\xff\xd8\xff"
PNG_SIG = b"\x89PNG\r\n\x1a\n"
RIFF = b"RIFF"

MAX_FILE_BYTES = 256 * 1024 * 1024  # skip giant files (databases, etc.)


# ---------------------------------------------------------------- JPEG ----
SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
               0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def parse_jpeg(buf, start):
    """Return (end_offset, width, height) or None. Walks marker segments so an
    embedded EXIF thumbnail (which has its own SOI/EOI) does not cut the
    image short. Handles baseline and progressive (multiple SOS) files."""
    n = len(buf)
    i = start + 2
    width = height = None
    in_scan = False
    while i < n:
        if in_scan:
            # Entropy-coded data: FF00 = stuffed byte, FFD0-FFD7 = restart.
            j = buf.find(b"\xff", i)
            if j < 0 or j + 1 >= n:
                return None
            m = buf[j + 1]
            if m == 0x00 or 0xD0 <= m <= 0xD7 or m == 0xFF:
                i = j + 1 if m == 0xFF else j + 2
                continue
            in_scan = False
            i = j  # fall through to marker handling
        if buf[i] != 0xFF:
            return None
        while i < n and buf[i] == 0xFF:  # fill bytes
            i += 1
        if i >= n:
            return None
        marker = buf[i]
        i += 1
        if marker == 0xD9:  # EOI
            if width is None:
                return None
            return i, width, height
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if i + 2 > n:
            return None
        seg_len = struct.unpack(">H", buf[i:i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            return None
        if marker in SOF_MARKERS and seg_len >= 7:
            height, width = struct.unpack(">HH", buf[i + 3:i + 7])
        i += seg_len
        if marker == 0xDA:  # SOS
            in_scan = True
    return None


# ----------------------------------------------------------------- PNG ----
def parse_png(buf, start):
    n = len(buf)
    i = start + 8
    width = height = None
    while i + 12 <= n:
        length = struct.unpack(">I", buf[i:i + 4])[0]
        ctype = buf[i + 4:i + 8]
        if length > 0x7FFFFFFF or i + 12 + length > n:
            return None
        if ctype == b"IHDR" and length >= 8:
            width, height = struct.unpack(">II", buf[i + 8:i + 16])
        i += 12 + length
        if ctype == b"IEND":
            if width is None:
                return None
            return i, width, height
    return None


# ---------------------------------------------------------------- WebP ----
def parse_webp(buf, start):
    if buf[start + 8:start + 12] != b"WEBP":
        return None
    size = struct.unpack("<I", buf[start + 4:start + 8])[0]
    end = start + 8 + size
    if end > len(buf) or size < 12:
        return None
    c = start + 12
    fourcc = buf[c:c + 4]
    d = c + 8
    try:
        if fourcc == b"VP8X":
            w = 1 + int.from_bytes(buf[d + 4:d + 7], "little")
            h = 1 + int.from_bytes(buf[d + 7:d + 10], "little")
        elif fourcc == b"VP8 ":
            if buf[d + 3:d + 6] != b"\x9d\x01\x2a":
                return None
            w, h = struct.unpack("<HH", buf[d + 6:d + 10])
            w &= 0x3FFF
            h &= 0x3FFF
        elif fourcc == b"VP8L":
            if buf[d] != 0x2F:
                return None
            bits = int.from_bytes(buf[d + 1:d + 5], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
        else:
            return None
    except (IndexError, struct.error):
        return None
    return end, w, h


SIGS = [
    (JPEG_SOI, parse_jpeg, "jpg"),
    (PNG_SIG, parse_png, "png"),
    (RIFF, parse_webp, "webp"),
]


def carve(buf):
    """Yield (offset, end, width, height, ext) for every complete image."""
    for sig, parser, ext in SIGS:
        pos = 0
        while True:
            k = buf.find(sig, pos)
            if k < 0:
                break
            res = parser(buf, k)
            if res:
                end, w, h = res
                yield k, end, w, h, ext
                pos = end
            else:
                pos = k + 1


def default_profile_root(profile):
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        sys.exit("LOCALAPPDATA not set; pass --root explicitly.")
    return os.path.join(base, "Microsoft", "Edge", "User Data", profile)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="Folder to scan (default: Edge profile folder)")
    ap.add_argument("--profile", default="Default",
                    help='Edge profile folder name, e.g. "Default" or "Profile 1"')
    ap.add_argument("--out", default=os.path.join(os.getcwd(), "edge_images_out"))
    ap.add_argument("--min-width", type=int, default=1280,
                    help="Ignore images narrower than this (default 1280)")
    ap.add_argument("--min-height", type=int, default=600)
    ap.add_argument("--since-hours", type=float, default=0,
                    help="Only scan files modified in the last N hours (0 = all)")
    ap.add_argument("--top", type=int, default=15, help="How many to print")
    args = ap.parse_args()

    root = args.root or default_profile_root(args.profile)
    if not os.path.isdir(root):
        sys.exit(f"Folder not found: {root}")
    os.makedirs(args.out, exist_ok=True)
    cutoff = (dt.datetime.now().timestamp() - args.since_hours * 3600
              if args.since_hours > 0 else 0)

    seen = {}
    denied = 0
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        # Never descend into our own output folder.
        dirnames[:] = [d for d in dirnames
                       if os.path.abspath(os.path.join(dirpath, d)) != os.path.abspath(args.out)]
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.stat(path)
                if st.st_size < 1024 or st.st_size > MAX_FILE_BYTES:
                    continue
                if cutoff and st.st_mtime < cutoff:
                    continue
                with open(path, "rb") as f:
                    buf = f.read()
            except (PermissionError, OSError):
                denied += 1
                continue
            scanned += 1
            for off, end, w, h, ext in carve(buf):
                if w < args.min_width or h < args.min_height:
                    continue
                data = buf[off:end]
                digest = hashlib.sha256(data).hexdigest()
                if digest in seen:
                    continue
                fname = f"{w}x{h}_{digest[:8]}.{ext}"
                with open(os.path.join(args.out, fname), "wb") as o:
                    o.write(data)
                seen[digest] = {
                    "file": fname, "width": w, "height": h, "bytes": len(data),
                    "source": os.path.relpath(path, root), "offset": off,
                    "source_modified": dt.datetime.fromtimestamp(st.st_mtime)
                                         .isoformat(timespec="seconds"),
                    "sha256": digest,
                }

    rows = sorted(seen.values(),
                  key=lambda r: (r["width"] * r["height"], r["source_modified"]),
                  reverse=True)
    report = os.path.join(args.out, "report.csv")
    with open(report, "w", newline="", encoding="utf-8") as f:
        fields = ["file", "width", "height", "bytes", "source_modified",
                  "source", "offset", "sha256"]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    print(f"Scanned {scanned} files under {root}")
    if denied:
        print(f"Skipped {denied} files (locked/permission denied) - "
              f"close Edge and re-run if the image isn't found.")
    print(f"Extracted {len(rows)} unique images >= "
          f"{args.min_width}x{args.min_height} to {args.out}\n")
    for r in rows[:args.top]:
        print(f"{r['width']:>5}x{r['height']:<5} {r['bytes']/1024:>8.0f} KB  "
              f"{r['source_modified']}  {r['file']}  <- {r['source']}")
    print(f"\nFull list: {report}")


if __name__ == "__main__":
    main()
