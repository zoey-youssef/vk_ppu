#!/usr/bin/env python3
"""Copies one frame dump of the game harness (`gth dump`) into the repository as a scene.

    tools/dump/import-scene.py DUMP_DIR SCENE_ID

SCENE_ID is <game>_<scene>, such as truxton_fortress: lower-case letters, digits and underscores
(ZGAL uses it as a C++ namespace). The console in the dump's info.txt picks the system's
directory, and the scene is then:

    <system>/<SCENE_ID>/assets/    the video memory and registers, and info.txt
    tests/reference/<SCENE_ID>.png the dump's screenshot.png

The system's directory is genesis/, segacd/, pce/, pcecd/ or snes/. The repository is public, so
info.txt names the recording by its file name, without its path, and a Sega CD dump's wordram.bin and
asic.bin aren't imported: they are the CD unit's memory, which can hold parts of the disc or the BIOS,
and the picture is drawn without them.

A dump with perLine=yes (formatVersion 2) also has the files that say what changed while the picture
was drawn: the writes to each memory, the writes each line was drawn with, and on Genesis each
line's registers. They are imported with the rest.

A dump is refused, with nothing written, when its formatVersion isn't one that ppu reads, when it
has warnings, isn't from a recording or a pinned core, lacks a file or has one of the wrong size
or an unknown one, or when the scene exists already (delete it first to import it again).
Exit status: 0 imported, 1 refused, 2 usage.
Run check-scene.py on the dump first: this script doesn't compare its memory with its picture.
See tools/dump/README.md, "Importing a scene".
"""

import argparse
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# info.txt's formatVersions that ppu reads (the harness's docs/dump.md, "Format version"). Version 2
# added perLine=yes; a perLine=no dump of version 2 has version 1's files.
FORMAT_VERSIONS = ("1", "2")

# A file's size: bytes, ROWS (rows * rowBytes), LINES (8 bytes a row) or the info.txt key that
# counts its 8-byte rows
ROWS, LINES = "rows", "lines"

# info.txt's console: the system's directory, its files' sizes, and those of its perLine=yes files
SYSTEMS = {
    "Genesis": (
        "genesis",
        {"vram.bin": 65536, "cram.bin": 128, "vsram.bin": 80, "registers.bin": 24},
        {"line-registers.bin": ROWS, "palette-writes.bin": "paletteWrites",
         "vram-writes.bin": "vramWrites", "vsram-writes.bin": "vsramWrites", "line-writes.bin": LINES},
    ),
    "PC Engine": (
        "pce",
        {"vram.bin": 65536, "palette.bin": 1024, "sat.bin": 512, "registers.bin": ROWS},
        {"palette-writes.bin": "paletteWrites", "vram-writes.bin": "vramWrites", "line-writes.bin": LINES},
    ),
    "SNES": (
        "snes",
        {"vram.bin": 65536, "cgram.bin": 512, "oam.bin": 544, "registers.bin": ROWS},
        {"cgram-writes.bin": "paletteWrites", "vram-writes.bin": "vramWrites",
         "oam-writes.bin": "oamWrites", "line-writes.bin": LINES},
    ),
}
# A PC Engine CD game's dump has a PC Engine one's files: the disc adds RAM and sound, not video hardware
SYSTEMS["PC Engine CD"] = ("pcecd", *SYSTEMS["PC Engine"][1:])
# A Sega CD game's has a Genesis one's, and the files of LEFT_OUT
SYSTEMS["Sega CD"] = ("segacd", *SYSTEMS["Genesis"][1:])
# The files that a dump must have but a scene must not, and their sizes
LEFT_OUT = {"Sega CD": {"wordram.bin": 262144, "asic.bin": 56}}


class Refused(Exception):
    """Why a dump can't become a scene."""


def read_info(path):
    """info.txt's (key, value) pairs, in order."""
    pairs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if not separator:
            raise Refused(f"info.txt has a line that isn't key=value: {line!r}")
        pairs.append((key, value))
    return pairs


def number(info, key):
    if not re.fullmatch(r"[0-9]+", info.get(key, "")):
        raise Refused(f"info.txt's {key} isn't a number: {info.get(key)!r}")
    return int(info[key])


def file_sizes(info):
    """The dump's files, but screenshot.png and info.txt, and each one's size in bytes."""
    _, sizes, per_line = SYSTEMS[info["console"]]
    if info.get("perLine") not in ("yes", "no"):
        raise Refused(f"info.txt's perLine isn't yes or no: {info.get('perLine')!r}")
    if info["perLine"] == "yes":
        sizes = {**sizes, **per_line}
    lengths = {}
    for name, size in sizes.items():
        if size == ROWS:
            size = number(info, "rows") * number(info, "rowBytes")
        elif size == LINES:
            size = number(info, "rows") * 8
        elif isinstance(size, str):
            size = number(info, size) * 8
        lengths[name] = size
    return lengths


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or len(data) < 24:
        raise Refused("screenshot.png isn't a PNG")
    return struct.unpack(">II", data[16:24])


def import_scene(dump, scene, root=ROOT):
    """Imports the dump directory `dump` as `scene`; returns the scene's assets directory."""
    if not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)+", scene):
        raise Refused(f"{scene!r} isn't a scene id: <game>_<scene>, in a-z, 0-9 and _")
    pairs = read_info(dump / "info.txt")
    version = dict(pairs).get("formatVersion")
    if version is None:
        raise Refused("info.txt has no formatVersion: dump the frame again with a newer harness")
    if version not in FORMAT_VERSIONS:
        raise Refused(f"the dump's formatVersion is {version}, and ppu reads {', '.join(FORMAT_VERSIONS)}")
    warnings = [value for key, value in pairs if key == "warning"]
    if warnings:
        raise Refused("the dump has warnings: " + "; ".join(warnings))
    info = dict(pairs)

    if info.get("console") not in SYSTEMS:
        raise Refused(f"no scenes for console {info.get('console')!r}, only {', '.join(SYSTEMS)}")
    system = SYSTEMS[info["console"]][0]
    if not info.get("recording"):
        raise Refused("info.txt names no recording")
    if not re.fullmatch(r"[0-9a-f]{40}", info.get("pin", "")):
        raise Refused(f"the core isn't a pinned build (pin={info.get('pin')})")
    number(info, "frame")
    size = (number(info, "width"), number(info, "height"))
    sizes = file_sizes(info)
    left_out = LEFT_OUT.get(info["console"], {})

    names = {path.name for path in dump.iterdir()}
    expected = {*sizes, *left_out, "screenshot.png", "info.txt"}
    if names != expected:
        raise Refused(
            f"expected the files {', '.join(sorted(expected))};"
            f" missing: {', '.join(sorted(expected - names)) or 'none'},"
            f" unknown: {', '.join(sorted(names - expected)) or 'none'}"
        )
    files = {name: (dump / name).read_bytes() for name in sizes}
    for name, length in sizes.items():
        if len(files[name]) != length:
            raise Refused(f"{name} is {len(files[name])} bytes, not {length}")
    for name, length in left_out.items():
        if (dump / name).stat().st_size != length:
            raise Refused(f"{name} is {(dump / name).stat().st_size} bytes, not {length}")
    screenshot = (dump / "screenshot.png").read_bytes()
    if png_size(screenshot) != size:
        raise Refused(f"screenshot.png is {png_size(screenshot)}, info.txt says {size}")

    # The file name only, whichever system's separators the path has
    recording = re.split(r"[/\\]", info["recording"].rstrip("/\\"))[-1]
    lines = [f"{key}={recording if key == 'recording' else value}" for key, value in pairs]
    for line in lines:
        if "/" in line or "\\" in line:
            raise Refused(f"info.txt would commit a path: {line}")

    assets = root / system / scene / "assets"
    reference = root / "tests" / "reference" / f"{scene}.png"
    for path in (assets, reference):
        if path.exists():
            raise Refused(f"{path} exists already: delete the scene first to import it again")
    assets.mkdir(parents=True)
    reference.parent.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (assets / name).write_bytes(data)
    (assets / "info.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    reference.write_bytes(screenshot)
    return assets


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("dump", type=Path, metavar="DUMP_DIR")
    parser.add_argument("scene", metavar="SCENE_ID")
    args = parser.parse_args()
    try:
        assets = import_scene(args.dump, args.scene)
    except (Refused, OSError, UnicodeDecodeError) as error:
        print(f"import-scene.py: refused {args.dump}: {error}", file=sys.stderr)
        return 1
    print(f"Imported {assets.relative_to(ROOT)} and tests/reference/{args.scene}.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
