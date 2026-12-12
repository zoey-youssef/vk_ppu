#!/usr/bin/env python3
"""Tests the PC Engine sprites (pce/pce.zgal) against a redraw on the CPU.

    tests/pce/sprites_test.py COMPARE native|web     run from the repository root, by make

The scenes' own sprites are checked against the emulator's pictures. The cases here are made-up
sprite tables over random backgrounds (background_test.py's), each for something the scenes leave out
or could hide. They're drawn by the pce_background program, with validation, and must match every
pixel of tools/dump/check-scene.py's redraw. Where that redraw refuses a case or differs from Beetle
PCE Fast, the expected picture is built from redraws it does draw, as in background_test.py: see
cells_past_vram() and that file's display_width() and burst_mode().

Exits 1 if a case fails.
"""

import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from background_test import BACKGROUND, DISPLAYED, HEIGHT, SPRITES, burst_mode, display_width, options, random_case

IN_FRONT, WIDE, FLIP_X, FLIP_Y = 0x80, 0x100, 0x800, 0x8000
BLANK_CELLS = 504  # The last 8 cells of VRAM, the most a sprite has; cells_past_vram() clears them


def sprite(x, y, cell, attributes=IN_FRONT, rows=1):
    """(x, y) is the top left pixel in the display, `cell` the 16 x 16 pixels it starts at, and
    `rows` its height in cells: 1, 2 or 4."""
    return y + 64 & 1023, x + 32 & 1023, cell << 1, attributes | (0, 0, 1, 0, 3)[rows] << 12


def with_sprites(case, sprites):
    """The case with these sprites, given as their 4 words each, first in its table, and sprites on."""
    case = case.changed(FLAGS=lambda row: case.field("FLAGS", row) | SPRITES)
    for index, words in enumerate(sprites):
        case.words["sat.bin"][index * 4 : index * 4 + 4] = words
    return case


def random_sprites(seed, count=64, width=256):
    """Sprites of any size, place, priority, flips, palette and cell in VRAM."""
    source = random.Random(seed)
    return [
        sprite(
            source.randrange(-40, width + 8),
            source.randrange(-70, HEIGHT + 8),
            source.randrange(512),
            source.randrange(0x10000) & (IN_FRONT | WIDE | FLIP_X | FLIP_Y | 15),
            source.choice((1, 2, 4)),
        )
        for _ in range(count)
    ]


def sizes(flips):
    """Both widths by the four values of the height (2 and 3 are both 64 lines), from cells that
    aren't a multiple of the size, whose low bits don't count. The bits the VDC has no use for are
    set."""
    sprites = []
    for height in range(4):
        for wide in (0, WIDE):
            y, x, _, attributes = sprite(
                12 + height * 60 + (20 if wide else 0), 9 + height * 50, 0, IN_FRONT | wide | flips | height + 3
            )
            cell = 0x100 + height * 32 + (16 if wide else 0) + 7
            sprites.append((y | 0xFC00, x | 0xFC00, cell << 1 | 0xF800, attributes | height << 12 | 0x4670))
    return sprites


def limit():
    """More columns of 16 pixels on a line than the 16 it can have."""
    sprites = []
    # Lines 20 on: 16 sprites, and more that show only below the shorter ones
    sprites += [sprite(i * 15, 20, 0x100 + i * 8, IN_FRONT | i % 16, 1 + i % 2) for i in range(20)]
    # Lines 80 on: sprites beside the display count, and a wide one is two. The 16th column is a wide
    # sprite's left half, flipped or not, so its right half and the sprite after it don't show.
    for y, flip in ((80, 0), (120, FLIP_X)):
        sprites += [sprite(-32, y, 0x100, IN_FRONT | WIDE)] * 3 + [sprite(256 + i, y, 0x100) for i in range(9)]
        sprites += [sprite(30, y, 0x182, IN_FRONT | WIDE | flip | 5), sprite(100, y, 0x190)]
    return sprites


def cells_past_vram(case):
    """Sprites whose cells are from 512 on, past the end of VRAM, and the picture: they're blank, and
    count on their lines (check-scene.py wraps them to the start instead)."""
    clear = {at: 0 for at in range(BLANK_CELLS * 64, 0x8000)}
    case = case.changed(vram=clear)

    def sprites(past):
        hidden = [sprite(20 + i * 30, 30, past, IN_FRONT | WIDE | i, 4) for i in range(6)]
        seen = [sprite(10 + i * 30, 40, 0x100 + i * 8, IN_FRONT | i, 2) for i in range(6)]
        return hidden + seen  # 12 and 6 columns, of which 16 fit

    return with_sprites(case, sprites(0x278)), with_sprites(case, sprites(BLANK_CELLS)).draw()


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name, flips in (("", 0), (", flipped x", FLIP_X), (", flipped y", FLIP_Y), (", flipped both", FLIP_X | FLIP_Y)):
        yield drawn(f"sprite sizes{name}", with_sprites(random_case(30), sizes(flips)))
    # Stacks of sprites: every priority over every other and over the background's
    yield drawn("sprite priorities", with_sprites(random_case(31), random_sprites(31)))
    # Partly and wholly past each edge of the display
    places = [(-31, 20), (-9, 60), (-32, 100), (255, 20), (240, 60), (230, 100), (256, 140), (991, 180)]
    places += [(40, -63), (80, -5), (120, -64), (40, 241), (80, 200), (120, 242), (230, 230), (-9, -9)]
    places += [(120, 532)]  # Far below: its y has 10 bits
    edges = [sprite(x, y, 0x80 + i * 8, IN_FRONT | WIDE | i, 4) for i, (x, y) in enumerate(places)]
    yield drawn("sprites past the edges", with_sprites(random_case(32), edges))
    yield drawn("sprites past a line's limit", with_sprites(random_case(33), limit()))
    # The whole table, with exactly 16 columns on each line it covers
    whole = [sprite(3 + i % 8 * 31, 5 + i // 8 * 29, 0x80 + i * 2, IN_FRONT | WIDE | i % 16) for i in range(64)]
    yield drawn("64 sprites", with_sprites(random_case(34), whole))
    yield "sprite cells past VRAM", *cells_past_vram(random_case(35))

    # Bands of lines with both layers on, only sprites and only the background
    bands = (BACKGROUND | SPRITES, SPRITES, BACKGROUND)
    case = with_sprites(random_case(36), random_sprites(36))
    yield drawn("layers by line", case.changed(FLAGS=lambda row: DISPLAYED | bands[row // 16 % 3]))
    # A sprite's lines are counted from the display's first line, not the picture's
    case = with_sprites(random_case(37), random_sprites(37))
    yield drawn(
        "sprites with a border above and below",
        case.changed(
            FLAGS=lambda row: BACKGROUND | SPRITES | (DISPLAYED if 11 <= row < 203 else 0),
            LINE=lambda row: row - 11 & 0xFFFF if row >= 11 else 0,
        ),
    )
    yield "sprites in burst mode", *burst_mode(with_sprites(random_case(38), random_sprites(38)))
    yield "sprites, narrower display", *display_width(with_sprites(random_case(39), random_sprites(39)), 24)
    wide = with_sprites(random_case(40, width=341), random_sprites(40, width=341))
    yield "sprites, 341 pixels", *display_width(wide, 40, dot_clock=1)
    wide = with_sprites(random_case(41, width=512), random_sprites(41, width=512))
    yield "sprites, 512 pixels", *display_width(wide, 64, dot_clock=2)


if __name__ == "__main__":
    scene_cases.main(__doc__, "PC Engine sprites", "pce_background", cases, options)
