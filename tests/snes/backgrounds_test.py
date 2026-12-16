#!/usr/bin/env python3
"""Tests the Super Nintendo backgrounds (snes/snes.zgal) against a redraw on the CPU.

    tests/snes/backgrounds_test.py COMPARE native|web     run from the repository root, by make

The committed scenes use two modes (1 and 7), one window, for colour math alone, and the fixed
colour, added or subtracted, so the cases here are random video memory (from a fixed seed) under
registers that change from line to line: each mode drawn, 8 x 8 and 16 x 16 tiles, every tile map
size, Mode 7's matrix, flips and what's outside its map, the windows, colour math and the
brightness, and colours written while the picture is drawn. The scenes are drawn too, with their
sprites turned off. Each case is drawn by the snes_backgrounds program, with validation, and must
match every pixel of tools/dump/check-scene.py's redraw, which is written apart from the shader and
matches Snes9x on the scenes and on generated ROMs. Sprites are off in every case: sprites_test.py
draws them. The redraw refuses the modes the renderer doesn't draw, whose case builds the expected
picture from a redraw of what the renderer draws instead: see unsupported_modes().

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

SCENES = sorted(path.parent.name for path in Path("snes").glob("*/assets"))
NAMES = ("vram.bin", "cgram.bin", "oam.bin", "registers.bin")
PER_LINE = ("line-writes.bin", "cgram-writes.bin", "vram-writes.bin", "oam-writes.bin")
FIELDS = check_scene.SNES_FIELDS
WIDTH, HEIGHT = 256, 224
SPRITES = 0x10  # TM's and TS's bit for the sprites
MODES = (0x00, 0x01, 0x09, 0x03, 0x07)  # BGMODE's values for the modes drawn: 9 is 1 with BG3 in front


class Case:
    """A dump to draw: its files' bytes, with the registers as a list of rows of fields."""

    width, height = WIDTH, HEIGHT

    def __init__(self, files, rows):
        self.memory = dict(files)
        self.rows = [dict(row) for row in rows]

    @property
    def files(self):
        registers = b"".join(struct.pack("<45H", *(row[f] for f in FIELDS)) for row in self.rows)
        return {**self.memory, "registers.bin": registers}

    @property
    def palette_writes(self):
        return bool(self.memory.get("cgram-writes.bin"))

    def changed(self, memory=None, **fields):
        """A copy with files replaced, and register fields, each given by name as one value for every
        line or as a function of the line's row."""
        copy = Case({**self.memory, **(memory or {})}, self.rows)
        for name, value in fields.items():
            for row, registers in enumerate(copy.rows):
                registers[name] = value(row) if callable(value) else value
        return copy

    def without_sprites(self):
        return self.changed(TM=lambda row: self.rows[row]["TM"] & ~SPRITES,
                            TS=lambda row: self.rows[row]["TS"] & ~SPRITES)

    def draw(self):
        return check_scene.snes(self.files, WIDTH, HEIGHT)


def scene(name):
    assets = Path("snes") / name / "assets"
    files = {file: (assets / file).read_bytes() for file in NAMES + PER_LINE if (assets / file).exists()}
    registers = files.pop("registers.bin")
    rows = [dict(zip(FIELDS, struct.unpack_from("<45H", registers, row * 90))) for row in range(HEIGHT)]
    return Case(files, rows)


def random_mode7(source):
    """A line's Mode 7 registers: any 16-bit values on some lines, and on the others a matrix that turns
    and scales, up to 4 times, a view of the map or its edges."""
    names = ("M7A", "M7B", "M7C", "M7D", "M7X", "M7Y", "M7HOFS", "M7VOFS")
    row = {name: source.randrange(0x10000) for name in names}
    if source.random() < 0.75:
        for name in names[:4]:
            row[name] = source.randrange(-0x400, 0x400) & 0xFFFF
        for centre, scroll, size in (("M7X", "M7HOFS", WIDTH), ("M7Y", "M7VOFS", HEIGHT)):
            row[centre] = source.randrange(1024)
            row[scroll] = row[centre] - source.randrange(size) & 0xFFFF
    return {**row, "M7SEL": source.randrange(256)}


def random_case(seed, modes=(0x01,), **fields):
    """Random memory, with many transparent pixels, the backgrounds on the main screen without colour
    math, and on every line a random mode of `modes` (BGMODE values), tile map size, base, scroll and
    Mode 7 registers. Sprites are off; fields are changed as Case.changed changes them."""
    source, mode7 = random.Random(seed), random.Random(seed)
    # Clearing half of the bit planes' words makes 1 pixel in 4 or so transparent
    vram = [source.randrange(0x10000) & source.choice((0, 0xFFFF)) for _ in range(0x8000)]
    files = {
        "vram.bin": struct.pack("<32768H", *vram),
        "cgram.bin": struct.pack("<256H", *(source.randrange(0x8000) for _ in range(256))),
        "oam.bin": bytes(source.randrange(256) for _ in range(544)),
    }
    rows = []
    for _ in range(HEIGHT):
        row = dict.fromkeys(FIELDS, 0)
        row.update(
            INIDISP=15,
            BGMODE=source.choice(modes) | source.randrange(16) << 4,  # 16 x 16 tiles by background
            BG12NBA=source.randrange(256),
            BG34NBA=source.randrange(256),
            TM=0x0F,
            **random_mode7(mode7),
        )
        for n in range(1, 5):
            row[f"BG{n}SC"] = source.randrange(256)
            row[f"BG{n}HOFS"] = source.randrange(0x400)
            row[f"BG{n}VOFS"] = source.randrange(0x400)
        rows.append(row)
    return Case(files, rows).changed(**fields)


def random_by_line(seed, values):
    """A function of the row giving one of values, chosen at random (from a fixed seed)."""
    source = random.Random(seed)
    chosen = [source.choice(values) for _ in range(HEIGHT)]
    return lambda row: chosen[row]


def palette_writes(case, seed, count, first_line=0):
    """The case with `count` random colour writes made while the picture was drawn, the first before
    row first_line, spread over the lines after it."""
    source = random.Random(seed)
    writes = b"".join(
        struct.pack("<4H", 0, 0, source.randrange(256), source.randrange(0x8000)) for _ in range(count)
    )
    reached = sorted(source.randrange(count + 1) for _ in range(HEIGHT - first_line))
    counts = [0] * first_line + reached
    counts[-1] = count
    lines = b"".join(struct.pack("<4H", n, 0, 0, 0) for n in counts)
    return case.changed({"cgram-writes.bin": writes, "line-writes.bin": lines})


def unsupported_modes(case):
    """Lines in modes 2 and 4 to 6, which the renderer doesn't draw, and the picture: those lines
    show no background (the backdrop, with its colour math), as a mode 1 line with them off would."""
    modes = random_by_line(70, (0x01, 0x02, 0x04, 0x05, 0x06))
    drawn = case.changed(BGMODE=modes)

    def off(name):
        return lambda row: drawn.rows[row][name] & (0xF0 if modes(row) != 1 else 0xFF)

    expected = drawn.changed(BGMODE=1, TM=off("TM"), TS=off("TS"))
    return drawn, expected.draw()


def mode7_view(seed, **fields):
    """Mode 7 on every line, with the map's top left corner in the middle of the picture: half its size,
    and a little turned."""
    view = {"M7A": 0x200, "M7B": 0x60, "M7C": 0x10000 - 0x60, "M7D": 0x200, "M7SEL": 0,
            "M7HOFS": 0x2000 - WIDTH // 2, "M7VOFS": 0x2000 - HEIGHT // 2, "M7X": 0, "M7Y": 0}
    return random_case(seed, modes=(0x07,), **{**view, **fields})


def mode7_cases():
    """(name, case) of Mode 7's own cases, one for each thing that mode 7's random lines mix."""
    for name, m7sel in (("wraps", 0x00), ("wraps too", 0x40), ("is transparent", 0x80), ("is tile 0", 0xC0)):
        yield f"mode 7, outside the map {name}", mode7_view(90, M7SEL=m7sel)
    for name, flips in (("horizontally", 1), ("vertically", 2), ("both ways", 3)):
        yield f"mode 7 flipped {name}", mode7_view(91, M7SEL=0x80 | flips)
    # The flip mirrors the whole line: the background's window, on each screen, and the colour window
    # don't change what a column shows
    windows_by_line = {f"WH{i}": random_by_line(92 + i, range(256)) for i in range(4)}
    flipped = mode7_view(92, M7SEL=0x01, W12SEL=0x0A, TS=1, CGWSEL=2, CGADSUB=0x01, **windows_by_line)
    yield "mode 7 flipped, with windows on the main screen", flipped.changed(TMW=1)
    yield "mode 7 flipped, with windows on the sub screen", flipped.changed(TSW=1)
    for name, cgwsel in (("clipping to black", 0x42), ("preventing colour math", 0x12)):
        case = flipped.changed(W12SEL=0, WOBJSEL=0xA0, CGWSEL=cgwsel)
        yield f"mode 7 flipped, with windows {name}", case
    # The centre and the scrolls at and past the ends of 13 bits, with the unused bits on and off, and
    # their difference past 10 bits both ways. The map wraps, so every line shows it.
    ends = (0x0000, 0x03FF, 0x0400, 0x0FFF, 0x1000, 0x1C00, 0x1FFF)
    ends = [end | high for end in ends for high in (0, 0xE000)]
    ends = {name: random_by_line(96 + i, ends) for i, name in enumerate(("M7X", "M7Y", "M7HOFS", "M7VOFS"))}
    yield "mode 7, the ends of 13 bits", mode7_view(93, **ends)
    # A floor seen in perspective, as games draw: the scale changes on every line, under a sky in mode 1
    scale = [0x8000 // (row + 24) for row in range(HEIGHT)]
    floor = mode7_view(94, M7A=lambda row: scale[row], M7B=lambda row: scale[row] // 3,
                       M7C=lambda row: 0x10000 - scale[row] // 3, M7D=lambda row: scale[row])
    yield "mode 7 in perspective", floor
    yield "mode 7 from line 47, below mode 1", floor.changed(BGMODE=lambda row: 0x01 if row < 47 else 0x07)


def colour_math(seed, **fields):
    """A random case with colour math on every line: random CGWSEL (but direct colour), CGADSUB,
    fixed colour, sub screen and brightness, and random windows to clip and prevent it by."""
    by_line = random.Random(seed)
    rows = [
        dict(
            CGWSEL=by_line.randrange(256) & ~1,
            CGADSUB=by_line.randrange(256),
            COLDATA=by_line.randrange(0x8000),
            TS=by_line.randrange(16),
            INIDISP=by_line.randrange(16),
            WOBJSEL=by_line.randrange(256),
            WOBJLOG=by_line.randrange(16),
            WH0=by_line.randrange(256),
            WH1=by_line.randrange(256),
            WH2=by_line.randrange(256),
            WH3=by_line.randrange(256),
        )
        for _ in range(HEIGHT)
    ]
    names = rows[0].keys()
    by_name = {name: (lambda name: lambda row: rows[row][name])(name) for name in names}
    return random_case(seed, modes=MODES, **{**by_name, **fields})


def windows(seed):
    """A random case with each background windowed on the main and sub screens by random windows."""
    by_line = random.Random(seed)
    rows = [
        {name: by_line.randrange(256) for name in ("W12SEL", "W34SEL", "WBGLOG", "WH0", "WH1", "WH2", "WH3")}
        | {"TMW": by_line.randrange(16), "TSW": by_line.randrange(16), "TS": by_line.randrange(16)}
        for _ in range(HEIGHT)
    ]
    # The sub screen shows where colour math adds it, halved, to the main one
    fields = {name: (lambda name: lambda row: rows[row][name])(name) for name in rows[0]}
    return random_case(seed, modes=MODES, CGWSEL=2, CGADSUB=0x5F, **fields)


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name in SCENES:
        yield drawn(f"{name} without sprites", scene(name).without_sprites())
    for mode, bgmode in (("0", 0x00), ("1", 0x01), ("1 with BG3 in front", 0x09), ("3", 0x03), ("7", 0x07)):
        yield drawn(f"mode {mode}", random_case(10 + bgmode, modes=(bgmode,)))
    yield drawn("modes by line", random_case(20, modes=MODES))
    yield from ((name, case, case.draw()) for name, case in mode7_cases())
    case = random_case(21, modes=MODES, TM=random_by_line(22, range(16)))
    yield drawn("layers on the main screen by line", case)
    yield drawn("windows", windows(30))
    for seed in (40, 41, 42):
        yield drawn(f"colour math {seed - 39}", colour_math(seed))
    case = random_case(50, INIDISP=random_by_line(51, (0x0F, 0x80, 0x8F, 0x07)))
    yield drawn("forced blank by line", case)
    yield "modes not drawn", *unsupported_modes(random_case(60, modes=(0x01,), TS=0x0F, CGADSUB=0x3F))
    yield drawn("colours written while drawn", palette_writes(colour_math(80), 81, 500))
    yield drawn("colours written from line 100", palette_writes(random_case(82), 83, 40, first_line=100))


def options(case):
    return ["--palette-writes"] if case.palette_writes else []


if __name__ == "__main__":
    scene_cases.main(__doc__, "SNES backgrounds", "snes_backgrounds", cases, options)
