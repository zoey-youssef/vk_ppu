#!/usr/bin/env python3
"""Tests the Genesis sprites (genesis/genesis.zgal) against a redraw on the CPU.

    tests/genesis/sprites_test.py COMPARE native|web     run from the repository root, by make

The scenes' own sprites are checked against the emulator's pictures. The cases here are made-up
sprite lists over random planes (planes_test.py's), each for something the scenes leave out or could
hide. They're drawn by the genesis_planes program, with validation, and must match every pixel of
tools/dump/check-scene.py's redraw. That redraw also draws two things the renderer doesn't (the limit
on a line's sprite pixels, and masking by sprites at x 0), so no case may depend on them: drawable()
checks.

Exits 1 if a case fails.
"""

import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from planes_test import SPRITES, options, random_case
from scene_cases import check_scene

FLIP_X, FLIP_Y, PRIORITY = 0x800, 0x1000, 0x8000


def sprite(x, y, columns=1, rows=1, entry=1):
    """(x, y) is the top left pixel on the screen."""
    return x, y, columns, rows, entry


def with_sprites(case, sprites, links=None, table=SPRITES):
    """The case with these sprites in its table, and their links: each to the next, the last to 0,
    unless given as {index: next}."""
    words = []
    for index, (x, y, columns, rows, entry) in enumerate(sprites):
        following = (links or {}).get(index, (index + 1) % len(sprites))
        size = (columns - 1) << 10 | (rows - 1) << 8 | following
        for n, value in enumerate((y + 128 & 511, size, entry, x + 128 & 511)):
            words.append(("vram.bin", table // 2 + index * 4 + n, value))
    return case.changed(words=words)


def drawable(case):
    """The case, if no line reaches the limit of sprite pixels or has a sprite at x 0."""
    h40, table = case.width == 320, check_scene.words(case.files["vram.bin"], ">")
    sprites = check_scene.genesis_sprites(table, case.files["registers.bin"], h40)
    for y in range(case.height):
        line = [s for s in sprites if s[1] <= y < s[1] + s[3] * 8][: 20 if h40 else 16]
        if sum(s[2] * 8 for s in line) >= case.width or any(s[0] == -128 for s in line):
            raise ValueError(f"line {y} needs what the renderer doesn't draw")
    return case


def entries(seed):
    """Random tile map entries: any priority, palette, flips and tile."""
    source = random.Random(seed)
    while True:
        yield source.randrange(0x10000)


def grid(seed, count, across, step_x, step_y, columns, rows):
    """`count` sprites of one size in rows of `across`, with random entries."""
    return [
        sprite(5 + i % across * step_x, 3 + i // across * step_y, columns, rows, entry)
        for i, entry in zip(range(count), entries(seed))
    ]


def sizes(flips):
    """Every size, with the given flips."""
    return [
        sprite(10 + c * 70, 7 + r * 50, c + 1, r + 1, PRIORITY | flips | 0x2000 | 0x123 + c * 64 + r * 16)
        for r in range(4)
        for c in range(4)
    ]


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, drawable(case), case.draw()

    for name, flips in (("", 0), (", flipped x", FLIP_X), (", flipped y", FLIP_Y), (", flipped both", FLIP_X | FLIP_Y)):
        yield drawn(f"sprite sizes{name}", with_sprites(random_case(30), sizes(flips)))

    # Stacks of sprites, every priority over every other and over the planes'
    source, stacked = random.Random(31), []
    for (i, entry) in zip(range(72), entries(31)):
        x, y = i % 3 * 100 + source.randrange(40), i // 12 * 36 + source.randrange(16)
        stacked.append(sprite(x, y, source.randrange(1, 3), source.randrange(1, 5), entry))
    yield drawn("sprite priorities", with_sprites(random_case(31), stacked))
    yield drawn("sprites over the window", with_sprites(random_case(32, window_x=0x8A), stacked))

    # Partly and wholly past each edge of the screen
    edges = [
        sprite(x, y, 4, 4, entry)
        for (x, y), entry in zip(
            ((-31, 20), (-7, 60), (-32, 100), (319, 20), (300, 60), (320, 100), (383, 140))
            + ((40, -31), (80, -5), (120, -32), (40, 223), (80, 200), (120, 224), (300, 210), (-9, -9)),
            entries(33),
        )
    ]
    yield drawn("sprites past the edges", with_sprites(random_case(33), edges))
    low = [sprite(x * 50, 236 - x * 8, 2, 4, entry) for x, entry in zip(range(5), entries(34))]
    yield drawn("sprites, 240 lines", with_sprites(random_case(34, tall=True), low))
    yield drawn("sprite tiles past the last", with_sprites(random_case(35), [sprite(50, 50, 4, 4, 0x87FA)]))

    # More sprites on a line than its limit. Those beside the screen count, and the ones after the
    # limit still show on the lines that the first ones don't cover.
    for h40, limit in ((True, 20), (False, 16)):
        crowd = [sprite(-20, 40, 1, 2, PRIORITY | 5), sprite(350, 40, 1, 1, PRIORITY | 6)]
        crowd += [
            sprite(i * 10, 40, 1, 2 + i % 2, PRIORITY | entry) for i, entry in zip(range(limit + 4), entries(36))
        ]
        mode = "H40" if h40 else "H32"
        yield drawn(f"sprites past a line's limit, {mode}", with_sprites(random_case(36, h40=h40), crowd))

        # As many as the list can hold, and more in the table, which no link reaches
        whole = 80 if h40 else 64
        full = grid(37, whole + 4, 8, 28, 18, 2, 2)
        yield drawn(
            f"longest sprite list, {mode}",
            with_sprites(random_case(37, h40=h40), full, {whole - 1: whole}),
        )
        # A link past the table ends the list, as one to 0 does
        yield drawn(
            f"sprite link past the table, {mode}",
            with_sprites(random_case(38, h40=h40), full, {9: whole}),
        )

    # The links' order, not the table's, says which sprite is in front and which are drawn
    pile = [sprite(60 + i * 5, 60 + i * 3, 3, 3, PRIORITY | entry & 0x7FFF) for i, entry in zip(range(8), entries(39))]
    links = {0: 6, 6: 3, 3: 7, 7: 1, 1: 0, 2: 5, 4: 2, 5: 4}
    yield drawn("sprite link order", with_sprites(random_case(39), pile, links))
    # A list that never ends is walked until it has 80 sprites, so these two fill their lines' 20
    loop = [sprite(0, 0), sprite(70, 70, 1, 2, PRIORITY | 9), sprite(90, 74, 1, 2, PRIORITY | 12)]
    yield drawn("sprite links in a loop", with_sprites(random_case(40), loop, {2: 1}))

    # The table's address: register 5's bit 0 counts in H32 only
    few = grid(41, 12, 4, 50, 40, 3, 4)
    for h40 in (True, False):
        table = 0xFC00 if h40 else 0xFE00
        case = random_case(41, h40=h40).changed({5: 0x7F})
        yield drawn(f"sprite table address, {'H40' if h40 else 'H32'}", with_sprites(case, few, table=table))


if __name__ == "__main__":
    scene_cases.main(__doc__, "genesis sprites", "genesis_planes", cases, None, options)
