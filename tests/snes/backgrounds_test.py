#!/usr/bin/env python3
"""Tests the Super Nintendo backgrounds (snes/snes.zgal) against a redraw on the CPU.

    tests/snes/backgrounds_test.py COMPARE native|web     run from the repository root, by make
    tests/snes/backgrounds_test.py --write-masks          write tests/reference/<scene>.mask.png
    tests/snes/backgrounds_test.py --check-masks          check that each mask is its scene's sprites

The committed scene uses one mode, no windows and one kind of colour math, so the cases here are
random video memory (from a fixed seed) under registers that change from line to line: each mode
drawn, 8 x 8 and 16 x 16 tiles, every tile map size, the windows, colour math and the brightness,
and colours written while the picture is drawn. The scenes are drawn too, with their sprites turned
off. Each case is drawn by the snes_backgrounds program, with validation, and must match every pixel
of tools/dump/check-scene.py's redraw, which is written apart from the shader and matches Snes9x on
the scenes. Sprites are off in every case, as the renderer doesn't draw them yet. The redraw refuses
the modes the renderer doesn't draw, whose case builds the expected picture from a redraw of what
the renderer draws instead: see unsupported_modes().

A scene's mask is every pixel where one of its sprites is opaque, drawn with check-scene.py's sprite
code: the reference check leaves them out until the renderer draws sprites (SN2).

Exits 1 if a case or a mask check fails.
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


def random_case(seed, modes=(0x01,), **fields):
    """Random memory, with many transparent pixels, the backgrounds on the main screen without colour
    math, and on every line a random mode of `modes` (BGMODE values), tile map size, base and
    scroll. Sprites are off; fields are changed as Case.changed changes them."""
    source = random.Random(seed)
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
    """Lines in modes 2 and 4 to 7, which the renderer doesn't draw, and the picture: those lines
    show no background (the backdrop, with its colour math), as a mode 1 line with them off would."""
    modes = random_by_line(70, (0x01, 0x02, 0x04, 0x05, 0x06, 0x07))
    drawn = case.changed(BGMODE=modes)

    def off(name):
        return lambda row: drawn.rows[row][name] & (0xF0 if modes(row) != 1 else 0xFF)

    expected = drawn.changed(BGMODE=1, TM=off("TM"), TS=off("TS"))
    return drawn, expected.draw()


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
    return random_case(seed, modes=(0x00, 0x01, 0x09, 0x03), **{**by_name, **fields})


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
    return random_case(seed, modes=(0x00, 0x01, 0x09, 0x03), CGWSEL=2, CGADSUB=0x5F, **fields)


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name in SCENES:
        yield drawn(f"{name} without sprites", scene(name).without_sprites())
    for mode, bgmode in (("0", 0x00), ("1", 0x01), ("1 with BG3 in front", 0x09), ("3", 0x03)):
        yield drawn(f"mode {mode}", random_case(10 + bgmode, modes=(bgmode,)))
    yield drawn("modes by line", random_case(20, modes=(0x00, 0x01, 0x09, 0x03)))
    case = random_case(21, modes=(0x00, 0x01, 0x09, 0x03), TM=random_by_line(22, range(16)))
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


def masks():
    """Each scene's mask: white where one of its sprites is opaque, on lines with sprites on either
    screen and out of forced blank, else black."""
    out = {}
    for name in SCENES:
        case = scene(name)
        files = case.files
        lines = check_scene.Lines(files, HEIGHT, "<")
        cache, rows = {}, []
        for row, registers in enumerate(case.rows):
            shown = (registers["TM"] | registers["TS"]) & SPRITES and not registers["INIDISP"] & 0x80
            vram = check_scene.words(lines.memory("vram.bin", 1, row), "<")
            oam = lines.memory("oam.bin", 3, row)
            cache.clear()
            sprites = check_scene.snes_sprites(vram, oam, registers, row, cache) if shown else []
            rows.append(b"".join(b"\xff\xff\xff" if p >= 0 else b"\0\0\0" for _, p in sprites)
                        if shown else bytes(WIDTH * 3))
        out[name] = (WIDTH, HEIGHT, rows)
    return out


if __name__ == "__main__":
    scene_cases.main(__doc__, "SNES backgrounds", "snes_backgrounds", cases, options, masks)
