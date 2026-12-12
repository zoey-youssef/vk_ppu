#!/usr/bin/env python3
"""Tests the PC Engine background (pce/pce.zgal) against a redraw on the CPU.

    tests/pce/background_test.py COMPARE native|web     run from the repository root, by make
    tests/pce/background_test.py --write-masks          (re)write the scenes' sprite masks
    tests/pce/background_test.py --check-masks          check them, by make test-scripts (no GPU)

The committed scenes have one scroll, one tile map size and one display width, so the cases here are
random video memory (from a fixed seed) under every tile map size, with registers that change from
line to line, and the scenes themselves with their sprites turned off. Each is drawn by the
pce_background program, with validation, and must match every pixel of tools/dump/check-scene.py's
redraw, which is written apart from the shader and matches the emulator on the scenes. That redraw
refuses some registers, and differs from the emulator on tiles past the end of VRAM; those cases
build the expected picture from redraws of registers and memory it does draw, following Beetle PCE
Fast's source: see display_width(), layers_off(), burst_mode() and tiles_past_vram().

The masks (tests/reference/<scene>.mask.png) are white where the scene has an opaque sprite pixel:
the pixels the reference check skips while the renderer draws no sprites.

Exits 1 if a case fails.
"""

import random
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from scene_cases import check_scene

SCENES = sorted(path.parent.name for path in Path("pce").glob("*/assets"))
NAMES = ("vram.bin", "palette.bin", "sat.bin", "registers.bin")
HEIGHT = 242
# registers.bin's fields that the cases set (tools/dump/README.md, "PC Engine")
HDR, SCROLL_X, SCROLL_Y, FLAGS, LINE, MWR, VCE_CR = 6, 10, 11, 12, 13, 14, 15
BACKGROUND, SPRITES, BURST, DISPLAYED = 1, 2, 4, 8
BLANK_TILE = 0x7FF  # A tile of zeros in the random cases, the last in VRAM


class Case:
    """A dump to draw: its files' 16-bit words, and the picture's width."""

    height = HEIGHT

    def __init__(self, words, width=256):
        self.words = {name: list(words[name]) for name in NAMES}
        self.width = width

    @property
    def files(self):
        return {name: struct.pack(f"<{len(data)}H", *data) for name, data in self.words.items()}

    def changed(self, width=None, vram=None, **fields):
        """A copy with VRAM words {address: value} changed, and register fields, each given by name
        (e.g. FLAGS=...) as one value for every line or as a function of the line's row."""
        copy = Case(self.words, width or self.width)
        for address, value in (vram or {}).items():
            copy.words["vram.bin"][address] = value
        for name, value in fields.items():
            for row in range(HEIGHT):
                copy.words["registers.bin"][row * 16 + globals()[name]] = (
                    value(row) if callable(value) else value
                )
        return copy

    def field(self, name, row):
        return self.words["registers.bin"][row * 16 + globals()[name]]

    def without_sprites(self):
        return self.changed(FLAGS=lambda row: self.field("FLAGS", row) & ~SPRITES)

    def colour(self, index):
        return check_scene.pce_colour(self.words["palette.bin"][index])

    def draw(self):
        return check_scene.pc_engine(self.files, self.width, HEIGHT)


def scene(name):
    files = {file: (Path("pce") / name / "assets" / file).read_bytes() for file in NAMES}
    return Case({file: check_scene.words(data, "<") for file, data in files.items()})


def random_case(seed, memory_width=0x10, width=256):
    """Random memory, with many transparent pixels, and a random scroll on every line."""
    source = random.Random(seed)
    # Clearing half of the bit planes' words makes 1 pixel in 4 or so transparent
    vram = [source.randrange(0x10000) & source.choice((0, 0xFFFF)) for _ in range(0x8000)]
    for address in range(128 * 64):  # The largest tile map: only tiles inside VRAM
        vram[address] = source.randrange(0x10000) & ~0x800
    vram[BLANK_TILE * 16 :] = [0] * 16
    words = {
        "vram.bin": vram,
        "palette.bin": [source.randrange(0x200) for _ in range(512)],
        "sat.bin": [0] * 256,
        "registers.bin": [0] * (HEIGHT * 16),
    }
    scrolls = [(source.randrange(0x400), source.randrange(0x200)) for _ in range(HEIGHT)]
    return Case(words, width).changed(
        HDR=31,
        SCROLL_X=lambda row: scrolls[row][0],
        SCROLL_Y=lambda row: scrolls[row][1],
        FLAGS=BACKGROUND | DISPLAYED,
        LINE=lambda row: row,
        MWR=memory_width,
    )


def display_width(case, tiles, dot_clock=0):
    """A display of `tiles` tiles, and the picture: the display is centred in a wider picture, between
    the border's colour, and cut off at the right of a narrower one."""
    inside = min(tiles * 8, case.width)
    left = (case.width - inside) // 2
    border = case.colour(256)
    rows = [
        border * left + row + border * (case.width - inside - left)
        for row in case.changed(width=inside).draw()
    ]
    return case.changed(HDR=0x0400 | tiles - 1, VCE_CR=dot_clock), rows


def layers_off(case):
    """Bands of lines with the background on, only sprites on (and none to draw), and both off after
    the display began, and the picture: the border's colour and colour 0 replace the background."""
    flags = (BACKGROUND | DISPLAYED, SPRITES | DISPLAYED, DISPLAYED)
    colours = (None, case.colour(256), case.colour(0))
    rows = [
        colours[row // 16 % 3] * case.width if row // 16 % 3 else line
        for row, line in enumerate(case.draw())
    ]
    return case.changed(FLAGS=lambda row: flags[row // 16 % 3]), rows


def burst_mode(case):
    """Lines in burst mode, where the VDC draws nothing, and the picture: the border's colour."""
    displayed = case.changed(FLAGS=lambda row: BACKGROUND | (0 if row < 100 else DISPLAYED))
    flags = BACKGROUND | DISPLAYED
    return case.changed(FLAGS=lambda row: flags | (BURST if row < 100 else 0)), displayed.draw()


def tiles_past_vram(case):
    """Tile map entries that name tiles from 2048 on, past the end of VRAM, and the picture: they're
    blank (check-scene.py wraps them to the start instead)."""
    # The map's words are tiles 0 to 511's too, so it names only later ones: changing entries
    # changes no tile
    case = case.changed(vram={at: case.words["vram.bin"][at] | 0x200 for at in range(128 * 64)})
    entries = {at: case.words["vram.bin"][at] for at in range(0, 128 * 64, 3)}
    expected = case.changed(vram={at: BLANK_TILE for at in entries})
    return case.changed(vram={at: entry | 0x800 for at, entry in entries.items()}), expected.draw()


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name in SCENES:
        yield drawn(f"{name} without sprites", scene(name).without_sprites())
    for size in range(8):
        columns, rows = (32, 64, 128, 128)[size & 3], 64 if size & 4 else 32
        name = f"{columns} x {rows} tiles" + (", width field 3" if size & 3 == 3 else "")
        yield drawn(name, random_case(size, memory_width=size << 4))
    case = random_case(8).changed(MWR=lambda row: row // 8 % 8 << 4)
    yield drawn("map size changes by line", case)
    case = random_case(9).changed(FLAGS=lambda row: BACKGROUND | (DISPLAYED if 11 <= row < 203 else 0))
    yield drawn("border above and below", case)
    yield "layers off", *layers_off(random_case(10))
    yield "burst mode", *burst_mode(random_case(11))
    yield "tiles past VRAM", *tiles_past_vram(random_case(12))
    yield "display narrower than the picture", *display_width(random_case(13), 24)
    yield "display wider than the picture", *display_width(random_case(14), 34)
    # The 7.16 MHz dot clock's width in Beetle PCE Fast (and gth dump), then in Mesen, which isn't a
    # whole number of the shader's 8-pixel workgroups
    yield "352 pixels", *display_width(random_case(17, width=352), 40, dot_clock=1)
    yield "341 pixels", *display_width(random_case(15, width=341), 40, dot_clock=1)
    yield "512 pixels", *display_width(random_case(16, width=512), 64, dot_clock=2)


def sprite_mask(case):
    """Rows of RGB bytes, white where the case has an opaque sprite pixel and black elsewhere."""
    sat = case.words["sat.bin"]
    sprites = [sat[i : i + 4] for i in range(0, 256, 4)]
    rows = []
    for row in range(HEIGHT):
        line = [(0, 0)] * case.width
        if case.field("FLAGS", row) & (DISPLAYED | SPRITES) == DISPLAYED | SPRITES:
            line = check_scene.pce_sprite_line(
                case.words["vram.bin"], sprites, case.field("LINE", row), case.width
            )
        rows.append(b"".join(b"\xff\xff\xff" if opaque else b"\0\0\0" for _, opaque in line))
    return rows


def masks():
    scenes = {name: scene(name) for name in SCENES}
    return {name: (case.width, HEIGHT, sprite_mask(case)) for name, case in scenes.items()}


def options(case):
    return ["--width", str(case.width)]


if __name__ == "__main__":
    scene_cases.main(__doc__, "PC Engine background", "pce_background", cases, masks, options)
