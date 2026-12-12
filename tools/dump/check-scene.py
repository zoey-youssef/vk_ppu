#!/usr/bin/env python3
"""Checks that a game harness frame dump (`gth dump`) matches its own screenshot.

    tools/dump/check-scene.py DUMP_DIR

Dumps hold the memory as it was at the frame's end. If the game changed video memory, colours or
registers while the picture was drawn, the dump can't reproduce the picture, and no renderer could
match it as a scene. This redraws the frame from the dump and compares every pixel.

It draws what plain frames use. Genesis: planes A and B with every scroll mode, the window, and
sprites with their per-line limits, but not shadow/highlight or interlace. PC Engine: the
background and sprites with the 16-per-line limit. A frame that needs anything else is reported as
different, never as matching.

Exit status: 0 every pixel matches, 1 some differ, 2 the dump can't be read.
See tools/dump/README.md, "Importing a scene".
"""

import argparse
import struct
import sys
import zlib
from pathlib import Path


def words(data, order):
    return struct.unpack(f"{order}{len(data) // 2}H", data)


def read_png(data):
    """(width, height, rows of RGB bytes) of a PNG as gth writes it: 8-bit RGB, filter 0."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("screenshot.png isn't a PNG")
    width, height, *kind = struct.unpack(">IIBBBBB", data[16:29])
    if kind != [8, 2, 0, 0, 0]:
        raise ValueError("screenshot.png isn't 8-bit RGB")
    at, packed = 8, b""
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            packed += data[at + 8 : at + 8 + length]
        at += 12 + length
    raw, stride = zlib.decompress(packed), width * 3 + 1
    if len(raw) != stride * height or any(raw[::stride]):
        raise ValueError("screenshot.png is cut short or uses PNG filters")
    return width, height, [raw[y * stride + 1 : (y + 1) * stride] for y in range(height)]


def rgb(red5, green6, blue5):
    """An RGB565 colour as the harness widens it to 8 bits a channel."""
    return bytes((red5 << 3 | red5 >> 2, green6 << 2 | green6 >> 4, blue5 << 3 | blue5 >> 2))


# ---- Genesis: rows of CRAM indices, and each index's colour ----


def genesis_colour(word):
    """CRAM's 0000BBB0GGG0RRR0 as Genesis Plus GX shows it: channel c is the 4-bit level 2c."""
    r, g, b = (word >> 1 & 7) << 1, (word >> 5 & 7) << 1, (word >> 9 & 7) << 1
    return rgb(r << 1 | r >> 3, g << 2 | g >> 2, b << 1 | b >> 3)


def genesis(files, width, height):
    vram, reg = files["vram.bin"], files["registers.bin"]
    table, vsram = words(vram, ">"), words(files["vsram.bin"], ">")
    h40 = bool(reg[12] & 0x81)
    if (width, height) != (320 if h40 else 256, 240 if reg[1] & 8 else 224):
        raise ValueError(f"the registers don't give a {width} x {height} picture")
    colours = [genesis_colour(word) for word in words(files["cram.bin"], ">")]
    sizes = (32, 64, 32, 128)
    columns, rows = sizes[reg[16] & 3], sizes[reg[16] >> 4 & 3]
    window_x, window_y = (reg[17] & 31) * 16, (reg[18] & 31) * 8
    window_base = (reg[3] & (0x3C if h40 else 0x3E)) << 10
    sprites = genesis_sprites(table, reg, h40)

    def pixel(entry, x, y):
        """(priority, CRAM index) of a tile map entry's pixel; index 0 when transparent."""
        x, y = x ^ 7 if entry & 0x800 else x, y ^ 7 if entry & 0x1000 else y
        pair = vram[(entry & 0x7FF) * 32 + y * 4 + (x >> 1)]
        value = pair & 15 if x & 1 else pair >> 4
        return entry >> 15, value and value | entry >> 9 & 0x30

    def plane(base, k, x, y):
        mode = reg[11] & 3
        line = y if mode == 3 else y & ~7 if mode == 2 else 0
        y += vsram[(x >> 4) * 2 + k if reg[11] & 4 else k]
        x -= table[((reg[13] & 0x3F) << 10 | line * 4) // 2 + k]
        x, y = x % (columns * 8), y % (rows * 8)
        entry = table[(base // 2 + (y >> 3) * columns + (x >> 3)) % 0x8000]
        return pixel(entry, x & 7, y & 7)

    picture = []
    for y in range(height):
        line = sprite_line(sprites, pixel, y, width, 20 if h40 else 16)
        out = bytearray()
        window_row = y >= window_y if reg[18] & 0x80 else y < window_y
        for x in range(width):
            b = plane((reg[4] & 7) << 13, 1, x, y)
            if window_row or (x >= window_x if reg[17] & 0x80 else x < window_x):
                at = window_base // 2 + (y >> 3) * (64 if h40 else 32) + (x >> 3)
                a = pixel(table[at % 0x8000], x & 7, y & 7)
            else:
                a = plane((reg[2] & 0x38) << 10, 0, x, y)
            # Back to front: low-priority B, A, sprites, then the high-priority ones
            index = reg[7] & 63
            for priority in (0, 1):
                for layer in (b, a, line[x]):
                    if layer[1] and layer[0] == priority:
                        index = layer[1]
            out += colours[index]
        picture.append(bytes(out))
    return picture


def genesis_sprites(table, reg, h40):
    """The sprite list in link order: (x, y, columns, rows, tile map entry)."""
    base, limit = ((reg[5] & (0x7E if h40 else 0x7F)) << 9) // 2, 80 if h40 else 64
    sprites, index = [], 0
    for _ in range(limit):
        y, size, entry, x = table[base + index * 4 : base + index * 4 + 4]
        shape = (size >> 10 & 3) + 1, (size >> 8 & 3) + 1
        sprites.append(((x & 511) - 128, (y & 511) - 128, *shape, entry))
        index = size & 127
        if not 0 < index < limit:
            break
    return sprites


def sprite_line(sprites, pixel, y, width, limit):
    """Line y's sprite pixels, (priority, CRAM index) each: the first sprite in the list wins."""
    line, count, drawn = [(0, 0)] * width, 0, 0
    for left, top, columns, rows, entry in sprites:
        if not top <= y < top + rows * 8:
            continue
        count += 1
        # A sprite at x 0 (off screen) hides the ones after it, unless it is the line's first
        if count > limit or (left == -128 and count > 1):
            break
        row = y - top
        if entry & 0x1000:
            row = rows * 8 - 1 - row
        for i in range(columns * 8):
            if drawn == width:
                return line
            drawn += 1
            if 0 <= left + i < width and not line[left + i][1]:
                column = columns * 8 - 1 - i if entry & 0x800 else i
                tile = (entry + (column >> 3) * rows + (row >> 3)) & 0x7FF
                line[left + i] = pixel(entry & 0xE000 | tile, column & 7, row & 7)
    return line


# ---- PC Engine ----


def pce_colour(word):
    """The VCE's 0000000gggrrrbbb as Beetle PCE Fast shows it."""
    g, r, b = word >> 6 & 7, word >> 3 & 7, word & 7
    return rgb(r << 2 | r >> 1, g << 3 | g, b << 2 | b >> 1)


def pc_engine(files, width, height):
    vram, sat = words(files["vram.bin"], "<"), words(files["sat.bin"], "<")
    colours = [pce_colour(word) for word in words(files["palette.bin"], "<")]
    registers = words(files["registers.bin"], "<")
    if len(registers) != height * 16:
        raise ValueError("registers.bin doesn't have a row per screenshot row")
    sprites = [sat[i : i + 4] for i in range(0, 256, 4)]
    picture = []
    for at in range(0, len(registers), 16):
        row = registers[at : at + 16]
        scroll_x, scroll_y, flags, line, memory_width = row[10:15]
        if not flags & 8:  # outside the display: the border colour
            picture.append(colours[256] * width)
            continue
        columns, rows = (32, 64, 128, 128)[memory_width >> 4 & 3], 64 if memory_width & 64 else 32
        sprite = pce_sprite_line(vram, sprites, line, width) if flags & 2 else [(0, 0)] * width
        out = bytearray()
        for x in range(width):
            index = 0
            if flags & 1:
                px, py = (x + scroll_x) % (columns * 8), scroll_y % (rows * 8)
                entry = vram[(py >> 3) * columns + (px >> 3)]
                tile = (entry & 0xFFF) * 16 + (py & 7)
                low, high = vram[tile % 0x8000], vram[(tile + 8) % 0x8000]
                bit = 7 - (px & 7)
                value = low >> bit & 1 | (low >> bit + 8 & 1) << 1
                value |= (high >> bit & 1) << 2 | (high >> bit + 8 & 1) << 3
                index = value and value | entry >> 12 << 4
            in_front, pattern = sprite[x]
            if pattern and (in_front or not index):
                index = pattern
            out += colours[index]
        picture.append(bytes(out))
    return picture


def pce_sprite_line(vram, sprites, y, width):
    """The line's sprite pixels, (in front of the background, colour index) each."""
    line, count = [(0, 0)] * width, 0
    for top, left, pattern, attributes in sprites:
        rows = (1, 2, 4, 4)[attributes >> 12 & 3]
        row = y - ((top & 1023) - 64)
        if not 0 <= row < rows * 16:
            continue
        if attributes & 0x8000:
            row = rows * 16 - 1 - row
        columns = 2 if attributes & 0x100 else 1
        cell = (pattern >> 1 & 0x3FF) & ~((rows - 1) * 2 | columns - 1)
        for column in range(columns):
            count += 1
            if count > 16:
                return line
            source = columns - 1 - column if attributes & 0x800 else column
            at = (cell + (row >> 4) * 2 + source) * 64 + (row & 15)
            planes = [vram[(at + 16 * plane) % 0x8000] for plane in range(4)]
            for i in range(16):
                x = (left & 1023) - 32 + column * 16 + i
                if 0 <= x < width and not line[x][1]:
                    bit = i if attributes & 0x800 else 15 - i
                    value = sum((word >> bit & 1) << n for n, word in enumerate(planes))
                    if value:
                        line[x] = attributes >> 7 & 1, 256 | (attributes & 15) << 4 | value
    return line


# ---- The check ----

SYSTEMS = {
    "Genesis": (genesis, ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")),
    "PC Engine": (pc_engine, ("vram.bin", "palette.bin", "sat.bin", "registers.bin")),
}


def differences(dump):
    """The (x, y) of every screenshot pixel that the dump's memory doesn't reproduce."""
    info = (dump / "info.txt").read_text(encoding="utf-8").splitlines()
    console = next((line[8:] for line in info if line.startswith("console=")), None)
    if console not in SYSTEMS:
        raise ValueError(f"can't draw console {console!r}, only {', '.join(SYSTEMS)}")
    draw, names = SYSTEMS[console]
    width, height, screenshot = read_png((dump / "screenshot.png").read_bytes())
    picture = draw({name: (dump / name).read_bytes() for name in names}, width, height)
    return [
        (x, y)
        for y in range(height)
        if picture[y] != screenshot[y]
        for x in range(width)
        if picture[y][x * 3 : x * 3 + 3] != screenshot[y][x * 3 : x * 3 + 3]
    ]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("dump", type=Path, metavar="DUMP_DIR")
    dump = parser.parse_args().dump
    try:
        different = differences(dump)
    except (OSError, ValueError, IndexError, struct.error, zlib.error) as error:
        print(f"check-scene.py: can't check {dump}: {error}", file=sys.stderr)
        return 2
    print(f"{dump}: {len(different)} different pixels")
    if different:
        xs, ys = zip(*different)
        print(f"  in x {min(xs)} to {max(xs)}, y {min(ys)} to {max(ys)}: pick another frame")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
