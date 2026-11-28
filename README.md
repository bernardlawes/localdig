# localdig

**Dig your own files back out of the places apps hide them.**

`localdig` is a small Python toolkit for recovering and auditing media that
apps store on your own machine, such as browser caches, Electron app caches,
Windows Spotlight assets and the Explorer thumbnail cache. It also includes a
few image tools for cleaning up what you find.

The core is a **signature-based file carver**. It doesn't depend on any app's
internal file names or cache format. It scans raw bytes for known file
signatures, then parses each file's structure to find exactly where it ends.
What you get back are the **original bytes**, not re-encoded copies.

> **Status:** early. The Edge New Tab carver works today; the rest is on the
> roadmap below.

---

## Tools

| Tool | What it does | Status |
|---|---|---|
| **Edge NTP image carver** | Pulls full-resolution JPEG/PNG/WebP images out of a Microsoft Edge profile (HTTP cache, Service Worker CacheStorage, etc.) and ranks them by resolution, so you can find the New Tab background. | ✅ Working |
| **Electron app media carver** | Same engine, pointed at Chromium-based desktop apps: Teams, Slack, Discord, VS Code, Spotify and others. | 🛠 Planned |
| **Windows Spotlight extractor** | Copies lock-screen wallpapers out of `ContentDeliveryManager\...\Assets`, where they're saved with no file extension, and keeps only the real images (landscape and portrait). | 🛠 Planned |
| **Thumbnail cache extractor** | Parses `thumbcache_*.db` in `%LOCALAPPDATA%\Microsoft\Windows\Explorer`. It can recover thumbnails of images that have since been deleted. | 🛠 Planned |
| **More carver formats** | GIF, PDF, MP4/MOV (ISO BMFF box walking) and ZIP (end-of-central-directory parsing), added alongside JPEG, PNG and WebP. | 🛠 Planned |
| **Near-duplicate finder** | Groups visually identical or near-identical images (resized, recompressed, slightly cropped) with perceptual hashes (pHash/dHash). Cache dumps are full of these. | 🛠 Planned |
| **EXIF/GPS auditor & stripper** | Reports which photos carry location and device metadata, and strips it **without re-encoding** the image data. | 🛠 Planned |

---

## Quick start

Requires **Python 3.9+**. The carver uses only the standard library.

```bash
git clone https://github.com/bernardlawes/localdig.git
cd localdig
```

### Edge New Tab background

```bash
# Default profile, every image at least 1280x600
python tools/edge_ntp_image_carver.py

# A different profile, only files touched in the last 2 days
python tools/edge_ntp_image_carver.py --profile "Profile 1" --since-hours 48

# Scan a copied profile folder, wide images only
python tools/edge_ntp_image_carver.py --root "D:\backup\Edge\Default" --min-width 1600
```

Output goes to `./edge_images_out/`:

- images named `<width>x<height>_<sha8>.<ext>`, de-duplicated by SHA-256
- `report.csv` with the source file, byte offset, size, dimensions and source timestamp for each image

**Tip:** Edge keeps some cache files locked while it's running. If you see a lot
of "permission denied" skips, close Edge or scan a copy of the profile.

| Option | Default | Meaning |
|---|---|---|
| `--root` | Edge profile folder | Any folder to scan |
| `--profile` | `Default` | Edge profile name, e.g. `Profile 1` |
| `--out` | `./edge_images_out` | Output folder |
| `--min-width` / `--min-height` | `1280` / `600` | Skip smaller images |
| `--since-hours` | `0` (all) | Only scan files modified in the last N hours |
| `--top` | `15` | How many results to print |

---

## Planned CLI

Once the tools are packaged, everything will run from one command:

```bash
pipx install localdig

localdig carve <folder> [--types jpg,png,webp,gif,pdf,mp4,zip]
localdig edge      [--profile "Profile 1"]
localdig electron  [--app teams|slack|discord|vscode|spotify]
localdig spotlight [--out ./wallpapers]
localdig thumbs    [--out ./thumbs]
localdig dupes  <folder> [--threshold 6] [--move-to ./dupes]
localdig exif   <folder> [--report] [--strip] [--gps-only]
```

## Planned layout

```
localdig/
├── carve/            # signature registry + one parser per format
│   ├── jpeg.py
│   ├── png.py
│   ├── webp.py
│   └── ...
├── sources/          # known storage locations per app / OS feature
│   ├── edge.py
│   ├── electron.py
│   ├── spotlight.py
│   └── thumbcache.py
├── images/           # dupes (perceptual hash), exif audit/strip
└── cli.py
tools/                # standalone scripts, kept working during the move
tests/fixtures/       # small hand-made sample files (no real user data)
```

Adding a format to the carver means writing one function,
`parse(buf, start) -> (end, width, height) | None`, and registering its
signature.

---

## How the carver works

1. Walk the target folder and read each file in a sensible size range.
2. Search the bytes for format signatures (`FF D8 FF`, `\x89PNG\r\n\x1a\n`,
   `RIFF....WEBP`, ...).
3. At each hit, **parse the format's own structure** rather than searching
   for an end marker:
   - **JPEG:** walks the marker segments and the entropy-coded scan data, so
     an embedded EXIF thumbnail (which has its own start/end markers) doesn't
     cut the image short. Handles progressive files with multiple scans.
   - **PNG:** walks chunks by their length fields until `IEND`.
   - **WebP:** reads the RIFF size, then the VP8/VP8L/VP8X header for the
     dimensions.
4. Keep only complete images that pass the size filters, de-duplicate them
   by hash and write the original bytes out.

---

## Limitations

- Windows paths are the default; on other platforms, pass `--root` explicitly.
- Each file is read fully into memory (capped at 256 MB per file). Disk
  images will need an `mmap`-based reader.
- Signature carving can occasionally match random bytes that happen to look
  valid. An optional decode check with Pillow is planned.
- Compressed or encrypted stores aren't covered by raw carving and need a
  dedicated source module.

## Responsible use

This is meant for recovering **your own** data on **your own** machine.
Thumbnail and cache recovery can surface material you, or someone else using
the computer, thought was deleted, so handle the output with care.

## License

MIT. See [LICENSE](LICENSE).
