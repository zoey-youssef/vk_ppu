#!/usr/bin/env python3
"""Tests the Genesis sprites (genesis/genesis.zgal) against a redraw on the CPU.

    tests/genesis/sprites_test.py COMPARE native|web     run from the repository root, by make

The scenes' own sprites are checked against the emulator's pictures. The cases here are made-up
sprite lists over random planes (planes_test.py's) or, for the window's priorities, flat ones, each
for something the scenes leave out or could hide. They're drawn by the genesis_planes program, with
validation, and must match every pixel of tools/dump/check-scene.py's redraw, but for one rule that
redraw leaves out, see first_line_masked().

Exits 1 if a case fails.
"""

import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from planes_test import HSCROLL, SPRITES, options, random_case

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


def window_priorities():
    """Sprites over a window on the left half and plane A on the right half, all over plane B. Each
    layer is one colour. Across each half, 8 cells have every mix of plane B's priority, the window's
    or plane A's, and whether that one is opaque; the two rows of sprites have each priority."""
    case = random_case(45, window_x=10)
    blank, colour_a, colour_window, colour_b, colour_sprite = range(0x300, 0x305)  # Tiles
    words = [("vsram.bin", 0, 0), ("vsram.bin", 1, 0), ("vram.bin", HSCROLL // 2, 0)]
    words += [("vram.bin", HSCROLL // 2 + 1, 0)]
    for n in range(8):  # A sprite's 4 cells are 4 tiles from colour_sprite on
        words += [("vram.bin", (blank + n) * 16 + i, 0x1111 * min(n, 4)) for i in range(16)]
    words += [("cram.bin", n, colour) for n, colour in ((1, 0x00E), (2, 0x0E0), (3, 0xE00), (4, 0xEEE))]
    for cell in range(64 * 32):
        b, front, opaque = cell & 1, cell >> 1 & 1, cell >> 2 & 1
        for table, tile in ((0x0000, colour_a), (0xB000, colour_window)):
            words.append(("vram.bin", table // 2 + cell, front << 15 | (tile if opaque else blank)))
        words.append(("vram.bin", 0x4000 // 2 + cell, b << 15 | colour_b))
    rows = ((40, 0), (56, PRIORITY))
    return with_sprites(
        case.changed(words=words),
        [sprite(x, y, 4, 1, priority | colour_sprite) for y, priority in rows for x in (0, 32, 192, 224)],
    )


def first_line_masked(case, masked):
    """A case whose last line overflows and whose first line starts with a sprite at x 0, and the
    picture: the sprite masks, as the frame before ended with the same last line. `masked` is the case
    without the sprites this hides, for the first line."""
    return case, masked.draw()[:1] + case.draw()[1:]


def cases():
    """(name, case, expected rows) of every case."""

    def drawn(name, case):
        return name, case, case.draw()

    for name, flips in (("", 0), (", flipped x", FLIP_X), (", flipped y", FLIP_Y), (", flipped both", FLIP_X | FLIP_Y)):
        yield drawn(f"sprite sizes{name}", with_sprites(random_case(30), sizes(flips)))

    # Stacks of sprites, every priority over every other and over the planes'
    source, stacked = random.Random(31), []
    for (i, entry) in zip(range(72), entries(31)):
        x, y = i % 3 * 100 + source.randrange(40), i // 12 * 36 + source.randrange(16)
        stacked.append(sprite(x, y, source.randrange(1, 3), source.randrange(1, 5), entry))
    yield drawn("sprite priorities", with_sprites(random_case(31), stacked))
    yield drawn("sprites over the window", with_sprites(random_case(32, window_x=0x8A), stacked))
    yield drawn("window priorities", window_priorities())

    # With shadow/highlight on, over shadowed and normal planes: sprites of every palette and priority,
    # then only those of palette 3, whose colours 14 and 15 brighten and shadow instead
    for name, palette in (("every palette", 0), ("palette 3", 0x6000)):
        over = [(*where, entry | palette) for *where, entry in stacked]
        yield drawn(f"shadow and highlight, {name}", with_sprites(random_case(46).changed({12: 0x89}), over))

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

        # The limit of pixels. Lines 20 on: exactly reached by a whole sprite, so the next isn't drawn.
        # Lines 80 on: reached partway through a sprite, flipped or not, which loses its right part.
        # Sprites beside the screen count.
        width, wide = (320, 10) if h40 else (256, 8)
        visible = PRIORITY | 0x4000
        full_line = [sprite(330, 20 + i % 2, 4, 2, 1) for i in range(wide - 1)]
        full_line += [sprite(40, 20, 4, 2, visible | 0x111), sprite(100, 18, 4, 3, visible | 0x133)]
        for y, flip in ((80, 0), (120, FLIP_X)):
            full_line += [sprite(200, y, 4, 1, visible | flip | 0x199)]  # Keeps its right part
            full_line += [sprite(330, y, 4, 1, 1)] * (wide - 2) + [sprite(330, y, 1, 1, 1)]
            full_line += [sprite(60, y, 4, 1, visible | flip | 0x155), sprite(120, y, 1, 1, visible | 0x177)]
        yield drawn(f"line's limit of pixels, {mode}", with_sprites(random_case(42, h40=h40), full_line))

        # Masks. Each group: what comes before the mask on its lines, the mask, and what it may hide
        def hideable(y, rows=1):
            return sprite(150, y, 4, rows, visible | 0x200 + y)

        masks = [sprite(-128, 10), sprite(-128, 10), hideable(10)]  # None at another x before: hide nothing
        masks += [sprite(20, 40, 1, 2, visible | 7), sprite(-128, 44, 1, 1), hideable(40, 2)]
        masks += [sprite(350, 70), sprite(-128, 70), hideable(70)]  # Beside the screen is enough
        masks += [sprite(-128, 100), sprite(60, 100, 1, 1, visible | 9), sprite(-128, 100), hideable(100)]
        # Nothing before it on its lines, but the line above overflows: hides on its first line only
        masks += [sprite(330, 125, 4, 1, 1)] * wide + [sprite(-128, 133, 1, 1), hideable(130, 2)]
        # A masked sprite still uses up pixels, so these lines overflow and the one after them masks
        masks += [sprite(330, 160), sprite(-128, 160)] + [sprite(330, 160, 4, 1, 1)] * wide
        masks += [sprite(-128, 168), hideable(168)]
        # A line whose sprites reach its limit of pixels only past its limit of sprites doesn't overflow
        masks += [sprite(330, 190)] * limit + [sprite(330, 190, 4)] * wide + [sprite(-128, 198), hideable(198)]
        yield drawn(f"sprite masks, {mode}", with_sprites(random_case(43, h40=h40), masks))

        for tall, name in ((False, mode), (True, f"{mode}, 240 lines")):
            case = random_case(44, h40=h40, tall=tall)
            bottom = [sprite(330, case.height - 1, 4, 1, 1)] * wide
            mask = bottom + [sprite(-128, 0)]
            yield (
                f"mask on the first line, {name}",
                *first_line_masked(
                    with_sprites(case, mask + [hideable(0, 2)]), with_sprites(case, mask)
                ),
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
    scene_cases.main(__doc__, "genesis sprites", "genesis_planes", cases, options)
