#!/usr/bin/env python3
"""Tests the Super Nintendo sprites (snes/snes.zgal) against a redraw on the CPU.

    tests/snes/sprites_test.py COMPARE native|web     run from the repository root, by make

The scenes are drawn whole. They use only small sprites in front of everything, so the other cases
are made-up sprite tables over random backgrounds (backgrounds_test.py's), each for something the
scenes leave out or could hide: every size and flip, the priorities in each mode, the limits of 32
sprites and 34 tiles a line, priority rotation, the tiles' addresses, the edges of the picture, the
sprites' window, and colour math. They're drawn by the snes_backgrounds program, with validation, and
must match every pixel of tools/dump/check-scene.py's redraw.

Exits 1 if a case fails.
"""

import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from backgrounds_test import (
    SCENES, SPRITES, colour_math, options, random_by_line, random_case, scene, unsupported_modes,
    windows,
)

FLIP_X, FLIP_Y = 0x40, 0x80
LAYERS = 0x0F | SPRITES  # TM's and TS's bits for everything


def sprite(x, y, tile, attributes=0, large=False):
    """(x, y) is the top left pixel in the picture, x from -256 to 255 and y modulo 256. The priority
    is attributes' bits 4 and 5, the palette bits 1 to 3, and bit 0 is the tile's bit 8."""
    return x & 511, y & 255, tile & 255, attributes, large


# What fills the rest of a table: left of the picture whatever its size, so on no line
HIDDEN = sprite(-128, 0, 0)


def with_sprites(case, sprites, **fields):
    """The case with these sprites, the first in front, and every layer on the main screen. fields are
    changed as Case.changed changes them."""
    low, high = bytearray(), bytearray(32)
    for i, (x, y, tile, attributes, large) in enumerate(sprites + [HIDDEN] * (128 - len(sprites))):
        low += bytes((x & 255, y, tile, attributes))
        high[i // 4] |= (x >> 8 | large << 1) << i % 4 * 2
    return case.changed({"oam.bin": bytes(low + high)}, **{"TM": LAYERS, **fields})


def random_sprites(seed, count=128):
    """Sprites of any place, size, tile, palette, priority and flips."""
    source = random.Random(seed)
    return [
        sprite(
            source.randrange(-70, 256),
            source.randrange(256),
            source.randrange(256),
            source.randrange(256),
            source.choice((False, True)),
        )
        for _ in range(count)
    ]


def sizes():
    """A small and a large sprite with each flip, in front of everything. No line has more than 32
    tiles."""
    return [
        sprite(column * 64, 4 + row * 70, 0x35 + column * 8, 0x30 | flips | column << 1, bool(row))
        for row in (0, 1)
        for column, flips in enumerate((0, FLIP_X, FLIP_Y, FLIP_X | FLIP_Y))
    ]


def sprite_limit():
    """More sprites on a line than the 32 it can have, 8 pixels wide, so never more than 34 tiles."""
    sprites = [sprite(i * 6, 10 + i % 3, i, 0x30 | i % 8 << 1) for i in range(40)]
    # Sprites left of the picture don't count, but those at X -256 do
    sprites += [sprite(-8 - i * 20, 60, 0) for i in range(10)]
    sprites += [sprite(i * 7, 60, i, 0x30 | i % 8 << 1) for i in range(34)]
    sprites += [sprite(-256, 100, 0)] * 5
    sprites += [sprite(i * 7, 100, i, 0x30 | i % 8 << 1) for i in range(32)]
    return sprites


def tile_limit():
    """More tiles on a line than the 34 it can have, with sprites 64 pixels wide: the front ones lose
    theirs, from the right."""
    sprites = [sprite(i * 45, 5, i * 16, 0x30 | i << 1 | (FLIP_X if i % 2 else 0), True) for i in range(5)]
    # Tiles outside the picture don't count: the first 3 sprites here have 1, 3 and 4 in it
    sprites += [sprite(x, 80, 0x40, 0x32, True) for x in (-57, 235, 224)]
    sprites += [sprite(20 + i * 50, 80, i * 16, 0x34 | i << 1, True) for i in range(4)]
    # Exactly 34 tiles: 4 sprites of 8 and 2 of 1
    sprites += [sprite(i * 64, 155, i * 16, 0x30 | i << 1, True) for i in range(4)]
    sprites += [sprite(30 + i * 100, 155, i, 0x38) for i in range(2)]
    return sprites


def tile_limit_at_x_minus_256():
    """Sprites 64 pixels wide at X -256, which show nothing but have 8 tiles each, behind, in front of
    and between ones that show."""
    bands = ((5, (0, 70, 140, -256, -256)), (80, (-256, -256, 0, 70, 140)), (155, (0, -256, 70, 140, 190)))
    sprites = []
    for y, places in bands:
        sprites += [sprite(x, y, i * 16, 0x30 | i << 1, True) for i, x in enumerate(places)]
    return sprites


def edges():
    """Sprites partly and wholly past each edge of the picture, and ones that wrap to its top."""
    places = [(-63, 0), (-64, 0), (-1, 70), (-7, 80), (-8, 90), (-9, 100), (-255, 110), (-256, 120)]
    places += [(255, 10), (249, 80), (248, 150), (100, 255), (130, 200), (160, 223), (190, 224), (40, 193)]
    return [
        sprite(x, y, 0x20 + i * 7, 0x30 | i % 8 << 1, large)
        for i, (x, y) in enumerate(places)
        for large in (False, True)
    ]


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name in SCENES:
        yield drawn(name, scene(name))
    for size in range(8):
        yield drawn(f"sprite sizes {size}", with_sprites(random_case(100 + size), sizes(), OBSEL=size << 5))
    # Stacks of sprites: every priority over every other and over the backgrounds'. A sprite in front
    # hides the others even where a background hides it.
    for mode, bgmode in (("0", 0x00), ("1", 0x01), ("1 with BG3 in front", 0x09), ("3", 0x03)):
        case = random_case(110 + bgmode, modes=(bgmode,))
        case = with_sprites(case, random_sprites(110 + bgmode), OBSEL=0x60)
        yield drawn(f"sprite priorities in mode {mode}", case)
    yield drawn("more than 32 sprites on a line", with_sprites(random_case(120), sprite_limit()))
    yield drawn("more than 34 tiles on a line", with_sprites(random_case(121), tile_limit(), OBSEL=0x40))
    case = with_sprites(random_case(124), tile_limit_at_x_minus_256(), OBSEL=0x40)
    yield drawn("more than 34 tiles with sprites at X -256", case)
    # OAMADD's bit 15 turns the rotation on, and its bits 1 to 7 are the front sprite
    for size in (0, 2):
        case = with_sprites(random_case(122), random_sprites(122 + size), OBSEL=size << 5)
        rotation = random_by_line(123 + size, range(0x10000))
        yield drawn(f"priority rotation, sizes {size}", case.changed(OAMADD=rotation))
    yield drawn("sprites past the edges", with_sprites(random_case(130), edges(), OBSEL=0x40))
    # Every base, gap and size of the tiles
    case = with_sprites(random_case(131), random_sprites(131, 60), OBSEL=random_by_line(132, range(256)))
    yield drawn("sprite tiles and sizes by line", case)

    modes = (0x00, 0x01, 0x09, 0x03)
    screens = {"TM": random_by_line(141, range(32)), "TS": random_by_line(142, range(32))}
    case = with_sprites(random_case(140, modes, CGWSEL=2, CGADSUB=0x7F), random_sprites(140, 70), **screens)
    yield drawn("sprites on the screens by line", case)
    # The sprites' window is in the low half of WOBJSEL and WOBJLOG
    values = {"WOBJSEL": 256, "WOBJLOG": 16, "TMW": 32, "TSW": 32, "TS": 32}
    windowed = {name: random_by_line(143 + i, range(values[name])) for i, name in enumerate(values)}
    case = with_sprites(windows(148), random_sprites(148, 70), CGADSUB=0x7F, **windowed)
    yield drawn("sprite window", case)
    # Sprites with palettes 0 to 3 take no colour math
    case = random_case(150, TS=0x0F, CGWSEL=2, CGADSUB=0x50)
    case = with_sprites(case, random_sprites(150, 60), OBSEL=0x60)
    yield drawn("colour math on sprites alone", case)
    for seed in (151, 152, 153):
        case = with_sprites(colour_math(seed), random_sprites(seed, 70), TS=random_by_line(seed, range(32)))
        yield drawn(f"sprites and colour math {seed - 150}", case)
    case = with_sprites(random_case(160, TS=LAYERS, CGWSEL=2, CGADSUB=0x7F), random_sprites(160, 70))
    yield "sprites in the modes not drawn", *unsupported_modes(case)


if __name__ == "__main__":
    scene_cases.main(__doc__, "SNES sprites", "snes_backgrounds", cases, options)
