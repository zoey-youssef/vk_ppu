#!/usr/bin/env python3
"""Tests the Genesis planes and window (genesis/genesis.zgal) against a redraw on the CPU.

    tests/genesis/planes_test.py COMPARE native|web     run from the repository root, by make
    tests/genesis/planes_test.py --write-masks          (re)write the scenes' sprite masks
    tests/genesis/planes_test.py --check-masks          check them, by make test-scripts (no GPU)

The committed scenes only scroll whole planes, so the cases here are random video memory (from a
fixed seed) under registers that turn on each scroll mode, plane size and window position, and the
scenes themselves with their sprites removed. Each is drawn by the genesis_planes program, with
validation, and must match every pixel of tools/dump/check-scene.py's redraw, which is written
apart from the shader and matches the emulator on the scenes. That redraw leaves out three details
of the hardware (as Genesis Plus GX draws it); their cases build the expected picture from several
redraws, see partial_column(), window_bug(), column_scroll_and_window() and first_lines_scroll().

The masks (tests/reference/<scene>.mask.png) are white where the scene has an opaque sprite pixel:
the pixels the reference check skips while the renderer draws no sprites.

Exits 1 if a case fails.
"""

import importlib.util
import random
import struct
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from png import write_png

spec = importlib.util.spec_from_file_location("check_scene", "tools/dump/check-scene.py")
check_scene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_scene)

SCENES = sorted(path.parent.name for path in Path("genesis").glob("*/assets"))
NAMES = ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")
HSCROLL, SPRITES = 0xC000, 0xFC00  # The random cases' tables


class Case:
    """A dump to draw: the files' bytes, and the picture's size from its registers."""

    def __init__(self, files):
        self.files = {name: bytearray(files[name]) for name in NAMES}
        registers = self.files["registers.bin"]
        self.width = 320 if registers[12] & 0x81 else 256
        self.height = 240 if registers[1] & 8 else 224

    def changed(self, registers=None, words=()):
        """A copy with registers {n: value} and (file, word index, value) words changed."""
        copy = Case(self.files)
        for n, value in (registers or {}).items():
            copy.files["registers.bin"][n] = value
        for name, at, value in words:
            copy.files[name][at * 2 : at * 2 + 2] = struct.pack(">H", value & 0xFFFF)
        return Case(copy.files)

    def without_sprites(self):
        """A copy whose sprite list is one sprite above the screen."""
        registers = self.files["registers.bin"]
        table = (registers[5] & (0x7E if self.width == 320 else 0x7F)) << 9
        return self.changed(words=[("vram.bin", table // 2 + i, 0) for i in range(4)])

    def word(self, name, at):
        return struct.unpack_from(">H", self.files[name], at * 2)[0]

    def draw(self):
        files = {name: bytes(data) for name, data in self.files.items()}
        return check_scene.genesis(files, self.width, self.height)


def mask_path(name):
    return Path("tests/reference") / f"{name}.mask.png"


def scene(name):
    return Case({file: (Path("genesis") / name / "assets" / file).read_bytes() for file in NAMES})


def random_case(seed, h40=True, tall=False, size=0x01, scroll=0, window_x=0, window_y=0):
    """Random memory, with many transparent pixels, no sprites, and the given registers."""
    source = random.Random(seed)

    def noise(size):
        nibbles = (source.choice((0, source.randrange(16))) for _ in range(size * 2))
        return bytearray(high << 4 | low for high, low in zip(nibbles, nibbles))

    registers = bytearray(24)
    registers[0], registers[1] = 0x04, 0x4C if tall else 0x44
    registers[2] = 0x00 >> 10  # Plane A at 0x0000
    registers[3] = 0xB800 >> 10  # The window at 0xB800, or 0xB000 in H40, which ignores bit 1
    registers[4] = 0x4000 >> 13  # Plane B at 0x4000
    registers[5], registers[13] = SPRITES >> 9, HSCROLL >> 10
    registers[7] = 0x2B  # The backdrop's colour
    registers[11], registers[12], registers[16] = scroll, 0x81 if h40 else 0, size
    registers[17], registers[18] = window_x, window_y
    files = {"vram.bin": noise(65536), "cram.bin": noise(128), "registers.bin": registers}
    files["vsram.bin"] = bytes(source.randrange(256) for _ in range(80))
    # No tile map entry names a tile in the horizontal scroll table (tiles 0x600 to 0x61F), so cases
    # can change scrolls without changing tiles
    for at in range(0, 65536, 2):
        if (files["vram.bin"][at] & 7) == 6 and files["vram.bin"][at + 1] < 0x20:
            files["vram.bin"][at] ^= 1
    case = Case(files)
    # Random horizontal scrolls, from all 16 bits
    words = [("vram.bin", HSCROLL // 2 + i, source.randrange(65536)) for i in range(512)]
    return case.changed(words=words).without_sprites()


def hscrolls(case, a, b):
    return case.changed(words=[("vram.bin", HSCROLL // 2, a), ("vram.bin", HSCROLL // 2 + 1, b)])


def whole_columns(case):
    """The case with its horizontal scrolls rounded to whole columns of 16 pixels."""
    at = HSCROLL // 2
    return case.changed(
        words=[("vram.bin", at + i, case.word("vram.bin", at + i) & 0xFFF0) for i in range(512)]
    )


def partial_column(case, scroll_a, scroll_b, fine):
    """Two-column vertical scroll with both planes moved right by `fine` pixels beyond a multiple of
    16, and the picture: the columns move with the planes, and the part of a column this leaves at the
    left edge scrolls by the last columns' two scrolls ANDed (H40) or 0 (H32)."""
    moved = hscrolls(case, scroll_a + fine, scroll_b + fine)
    edge_scroll = 0
    if case.width == 320:
        edge_scroll = case.word("vsram.bin", 38) & case.word("vsram.bin", 39)
    edge = moved.changed({11: 0}, [("vsram.bin", 0, edge_scroll), ("vsram.bin", 1, edge_scroll)])
    columns = hscrolls(case, scroll_a, scroll_b).draw()
    rows = [
        left[: fine * 3] + row[: (case.width - fine) * 3] for left, row in zip(edge.draw(), columns)
    ]
    return moved, rows


def window_bug(case, scroll_a, scroll_b):
    """A window on the left beside a plane A whose scroll isn't a multiple of 16, and the picture:
    plane A's partial column beside the window shows the tiles 16 pixels further right."""
    moved = hscrolls(case, scroll_a, scroll_b)
    left = (case.files["registers.bin"][17] & 31) * 16
    right = left + (scroll_a & 15)
    further = hscrolls(case, scroll_a - 16, scroll_b).draw()
    rows = [
        row[: left * 3] + other[left * 3 : right * 3] + row[right * 3 :]
        for row, other in zip(moved.draw(), further)
    ]
    return moved, rows


def column_scroll_and_window(case, scroll_a, fine):
    """Two-column vertical scroll and a window left or right of plane A, which is moved right by `fine`
    pixels beyond a multiple of 16, and the picture. Plane B is made transparent, so that what moves
    (plane A) and what doesn't (the window) can come from different redraws."""
    blank, at = 0x61F, 0x4000 // 2  # A tile in the scroll table's unused part, and plane B's map
    words = [("vram.bin", blank * 16 + i, 0) for i in range(16)]
    case = case.changed(words=words + [("vram.bin", at + i, blank) for i in range(0x1000)])
    window = case.files["registers.bin"][17]
    edge = (window & 31) * 16
    # Plane A without the window, and the window, which no scroll moves
    moved, plane = partial_column(case.changed({17: 0}), scroll_a, 0, fine)
    expected = moved.changed({17: window})
    windowed = expected.draw()
    if window & 0x80:
        rows = [row[: edge * 3] + other[edge * 3 :] for row, other in zip(plane, windowed)]
        return expected, rows
    # Beside a window on the left, the partial column has the window bug and the edge's scroll
    scroll = case.word("vsram.bin", 38) & case.word("vsram.bin", 39) if case.width == 320 else 0
    partial = hscrolls(case, scroll_a + fine - 16, 0).changed({11: 0, 17: 0}, [("vsram.bin", 0, scroll)])
    right = edge + fine
    rows = [
        other[: edge * 3] + bug[edge * 3 : right * 3] + row[right * 3 :]
        for other, bug, row in zip(windowed, partial.draw(), plane)
    ]
    return expected, rows


def first_lines_scroll(case):
    """The invalid horizontal scroll mode 1, and the picture: lines repeat the first 8's scrolls."""
    at = HSCROLL // 2
    repeated = [("vram.bin", at + i, case.word("vram.bin", at + i % 16)) for i in range(512)]
    return case.changed({11: 1}), case.changed({11: 3}, repeated).draw()


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name in SCENES:
        yield drawn(f"{name} without sprites", scene(name).without_sprites())
    yield drawn("scroll by screen", random_case(1))
    yield drawn("scroll by cell", random_case(2, scroll=2))
    yield drawn("scroll by line", random_case(3, scroll=3))
    yield "scroll by the first 8 lines", *first_lines_scroll(random_case(4))
    yield drawn("two-column vertical scroll", whole_columns(random_case(5, scroll=4)))
    yield drawn("two-column and line scroll", whole_columns(random_case(6, scroll=7)))
    case = random_case(7, scroll=4)
    yield "partial column, H40", *partial_column(case, 0x130, 0x2A0, 7)
    case = random_case(8, h40=False, scroll=4)
    yield "partial column, H32", *partial_column(case, 0x010, 0x3F0, 15)
    for size in (0x00, 0x01, 0x03, 0x10, 0x11, 0x30):
        columns, rows = ((size & 3) + 1) * 32, ((size >> 4) + 1) * 32
        yield drawn(f"{columns} x {rows} cells", random_case(0x100 + size, size=size, scroll=3))
    yield drawn("H32", random_case(9, h40=False, scroll=3))
    yield drawn("240 lines", random_case(10, tall=True, scroll=3))
    yield drawn("window right", random_case(11, window_x=0x8F))
    yield drawn("window left", hscrolls(random_case(12, window_x=5), 0x50, 0x123))
    yield "window left, partial column", *window_bug(random_case(13, window_x=5), 0x5B, 0x123)
    case = random_case(18, scroll=4, window_x=5)
    yield "column scroll, window left", *column_scroll_and_window(case, 0x50, 11)
    case = random_case(19, scroll=4, window_x=0x8C)
    yield "column scroll, window right", *column_scroll_and_window(case, 0x50, 11)
    yield drawn("window above", random_case(14, window_y=6, scroll=3))
    yield drawn("window below", random_case(15, window_y=0x94, scroll=3))
    yield drawn("window right and below", random_case(16, window_x=0x8C, window_y=0x90))
    yield drawn("window past the right edge, H32", random_case(17, h40=False, window_x=0x1F))


def run(compare, kind):
    root = Path("build/web/genesis_planes" if kind == "web" else "build/genesis_planes")
    program = ["node", root / "genesis_planes.zgal.main.js"] if kind == "web" else [root / "genesis_planes"]
    out = Path("build/screenshots-web" if kind == "web" else "build/screenshots") / "genesis_planes"
    failed, total = [], 0
    for name, case, rows in cases():
        total += 1
        directory = out / name.replace(" ", "_").replace(",", "")
        for file, data in case.files.items():
            (root / "assets").mkdir(parents=True, exist_ok=True)
            (root / "assets" / file).write_bytes(data)
        expected, received = directory / "expected.png", directory / "received.png"
        write_png(expected, case.width, case.height, rows)
        received.unlink(missing_ok=True)
        size = ["--width", str(case.width), "--height", str(case.height)]
        options = ["--frames", "1", "--capture", received, "--validation"]
        ok = (
            subprocess.run([*program, *size, *options], check=False).returncode == 0
            and subprocess.run([compare, expected, received], check=False).returncode == 0
        )
        print(f"{'ok  ' if ok else 'FAIL'} genesis planes: {name}", flush=True)
        if not ok:
            failed.append(name)
    print(f"genesis planes: {total - len(failed)}/{total} cases ok", end="")
    print(f"; failed: {', '.join(failed)}" if failed else "")
    return 1 if failed else 0


def sprite_mask(case):
    """Rows of RGB bytes, white where the case has an opaque sprite pixel and black elsewhere."""
    vram, registers = case.files["vram.bin"], case.files["registers.bin"]
    h40 = case.width == 320
    sprites = check_scene.genesis_sprites(check_scene.words(vram, ">"), registers, h40)

    def pixel(entry, x, y):
        """As check-scene.py's, with any opaque pixel 1."""
        x, y = x ^ 7 if entry & 0x800 else x, y ^ 7 if entry & 0x1000 else y
        pair = vram[(entry & 0x7FF) * 32 + y * 4 + (x >> 1)]
        return 0, 1 if (pair & 15 if x & 1 else pair >> 4) else 0

    rows, overflowed = [], False
    for y in range(case.height):
        line, overflowed = check_scene.sprite_line(
            sprites, pixel, y, case.width, 20 if h40 else 16, overflowed
        )
        rows.append(b"".join(b"\xff\xff\xff" if opaque else b"\0\0\0" for _, opaque in line))
    return rows


def write_masks():
    for name in SCENES:
        case, path = scene(name), mask_path(name)
        rows = sprite_mask(case)
        write_png(path, case.width, case.height, rows)
        masked = sum(row.count(0xFF) for row in rows) // 3
        print(f"{path}: {masked} of {case.width * case.height} pixels are a sprite's")


def check_masks():
    """Whether every committed mask is exactly its scene's sprite pixels."""
    status = 0
    for name in SCENES:
        case, path = scene(name), mask_path(name)
        if not path.exists():  # Nothing is left out of this scene's reference check
            continue
        same = check_scene.read_png(path.read_bytes()) == (case.width, case.height, sprite_mask(case))
        print(f"{'PASS' if same else 'FAIL'} {path} is the scene's sprite pixels")
        status = status if same else 1
    return status


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-masks"]:
        write_masks()
    elif sys.argv[1:] == ["--check-masks"]:
        sys.exit(check_masks())
    elif len(sys.argv) == 3 and sys.argv[2] in ("native", "web"):
        sys.exit(run(sys.argv[1], sys.argv[2]))
    else:
        sys.exit(__doc__)
