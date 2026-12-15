#!/usr/bin/env python3
"""Checks that a game harness frame dump (`gth dump`) matches its own screenshot.

    tools/dump/check-scene.py DUMP_DIR

This redraws the frame from the dump and compares every pixel. A perLine=yes dump (formatVersion 2)
says what each line was drawn with: its registers, and the memory with the writes made before it.
A perLine=no dump holds only the frame's end, so if the game changed video memory, colours or
registers while the picture was drawn, it can't reproduce the picture, and no renderer could match
it as a scene.

It draws what plain frames use. Genesis: planes A and B, scrolled as a whole, per line or per
cell, the window, and sprites with their per-line limits and masking. PC Engine: the background
and sprites with the 16-per-line limit. A dump whose registers turn on something else is refused
by name, whatever its picture looks like: GENESIS_UNDRAWN and PCE_UNDRAWN list what is refused.

Exit status: 0 every pixel matches, 1 some differ, 2 the dump can't be checked (refused as above,
or unreadable).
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


def refuse_undrawn(features, registers):
    """ValueError naming the first of `features` (name, test) that `registers` turn on."""
    for name, is_on in features:
        if is_on(registers):
            raise ValueError(f"its registers have {name}, which this check doesn't draw")


# ---- Memory as each line was drawn ----

# Each memory file's writes file (the harness's docs/dump.md, "Mid-frame changes")
WRITES = {
    "vram.bin": "vram-writes.bin",
    "cram.bin": "palette-writes.bin",
    "vsram.bin": "vsram-writes.bin",
    "palette.bin": "palette-writes.bin",
    "cgram.bin": "cgram-writes.bin",
    "oam.bin": "oam-writes.bin",
}


class Lines:
    """The memory each row of the picture was drawn with. A perLine=yes dump's memory files hold
    the display's start, and the row's counts in line-writes.bin say how many of each memory's
    writes to apply. Without line-writes.bin (perLine=no), every row has the files as they are."""

    def __init__(self, files, rows, order):
        self.files, self.order, self.versions = files, order, {}
        counts = files.get("line-writes.bin")
        if counts is None:
            self.counts = [(0, 0, 0, 0)] * rows
        elif len(counts) != rows * 8:
            raise ValueError("line-writes.bin doesn't have a row per screenshot row")
        else:
            self.counts = [struct.unpack_from("<4H", counts, at) for at in range(0, len(counts), 8)]

    def memory(self, name, field, row):
        """The memory file `name` with the first n of its writes applied, n from field `field` of
        the row's counts."""
        n = self.counts[row][field]
        if (name, n) not in self.versions:
            log, data = self.files.get(WRITES[name], b""), bytearray(self.files[name])
            if n * 8 > len(log):
                raise ValueError(f"line-writes.bin counts more writes than {WRITES[name]} has")
            for at in range(0, n * 8, 8):
                _, _, index, value = struct.unpack_from("<4H", log, at)
                if index * 2 >= len(data):
                    raise ValueError(f"{WRITES[name]} writes past the end of {name}")
                struct.pack_into(f"{self.order}H", data, index * 2, value)
            self.versions[name, n] = bytes(data)
        return self.versions[name, n]


# ---- Genesis: rows of CRAM indices, and each index's colour ----


def genesis_colour(word):
    """CRAM's 0000BBB0GGG0RRR0 as Genesis Plus GX shows it: channel c is the 4-bit level 2c."""
    r, g, b = (word >> 1 & 7) << 1, (word >> 5 & 7) << 1, (word >> 9 & 7) << 1
    return rgb(r << 1 | r >> 3, g << 2 | g >> 2, b << 1 | b >> 3)


# Register settings that change the picture and that genesis() doesn't draw, tested on each line's
# registers. In a perLine=no dump they are the frame's end values, so one can be on although the
# picture was drawn without it: a renderer, which has only the registers, couldn't match it either.
GENESIS_UNDRAWN = (
    ("the display off", lambda reg: not reg[1] & 0x40 or reg[0] & 0x01),
    ("mode 4", lambda reg: not reg[1] & 0x04),
    ("128 KB video memory", lambda reg: reg[1] & 0x80),
    ("the left column blanked", lambda reg: reg[0] & 0x20),
    ("reduced colours", lambda reg: not reg[0] & 0x04),
    ("shadow/highlight", lambda reg: reg[12] & 0x08),
    ("interlace", lambda reg: reg[12] & 0x06),
    ("only one of the two H40 bits", lambda reg: reg[12] & 0x81 in (0x01, 0x80)),
    ("the invalid horizontal scroll mode 1", lambda reg: reg[11] & 3 == 1),
    ("an invalid plane size", lambda reg: reg[16] & 0x33 not in (0, 0x01, 0x03, 0x10, 0x11, 0x30)),
)


def genesis(files, width, height):
    lines = Lines(files, height, ">")
    if "line-registers.bin" in files:
        rows = files["line-registers.bin"]
        if len(rows) != height * 64:
            raise ValueError("line-registers.bin doesn't have a row per screenshot row")
        registers = [rows[at : at + 48 : 2] for at in range(0, len(rows), 64)]
    else:
        registers = [files["registers.bin"]] * height
    drawers = {}
    picture, overflowed = [], False
    for y in range(height):
        # The VDP reads a line's sprite list a line early, with the registers of then
        key = (registers[y], registers[y - 1 if y else 0], *lines.counts[y][:4])
        if key not in drawers:
            drawers[key] = genesis_line(lines, y, *key[:2], width, height)
        line, overflowed = drawers[key](y, overflowed)
        picture.append(line)
    return picture


def genesis_line(lines, y, reg, sprite_reg, width, height):
    """A function that draws line y, or any line drawn with the same registers and memory as it:
    (y, whether the line before overflowed) -> (the line's RGB bytes, whether it overflowed)."""
    refuse_undrawn(GENESIS_UNDRAWN, reg)
    vram = lines.memory("vram.bin", 1, y)
    table, vsram = words(vram, ">"), words(lines.memory("vsram.bin", 2, y), ">")
    h40 = bool(reg[12] & 0x81)
    if (width, height) != (320 if h40 else 256, 240 if reg[1] & 8 else 224):
        raise ValueError(f"the registers don't give a {width} x {height} picture")
    colours = [genesis_colour(word) for word in words(lines.memory("cram.bin", 0, y), ">")]
    sizes = {0: 32, 1: 64, 3: 128}
    columns, rows = sizes[reg[16] & 3], sizes[reg[16] >> 4 & 3]
    window_x, window_y = (reg[17] & 31) * 16, (reg[18] & 31) * 8
    window_base = (reg[3] & (0x3C if h40 else 0x3E)) << 10
    sprite_table = words(lines.memory("vram.bin", 3, y), ">")
    sprites = genesis_sprites(sprite_table, sprite_reg, bool(sprite_reg[12] & 0x81))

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

    def draw(y, overflowed):
        line, overflowed = sprite_line(sprites, pixel, y, width, 20 if h40 else 16, overflowed)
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
        return bytes(out), overflowed

    return draw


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


def sprite_line(sprites, pixel, y, width, limit, overflowed):
    """Line y's sprite pixels, (priority, CRAM index) each, where the first sprite in the list
    wins, and whether the line overflowed (used up its sprite pixels); `overflowed` is line y - 1's.

    A sprite at x 0 (off screen) hides the ones after it, if one with another x came before it on
    the line or the previous line overflowed. Hidden sprites still use up the line's pixels."""
    line, count, drawn = [(0, 0)] * width, 0, 0
    can_mask, masked = overflowed, False
    for left, top, columns, rows, entry in sprites:
        if not top <= y < top + rows * 8:
            continue
        count += 1
        if count > limit:
            break
        if left != -128:
            can_mask = True
        elif can_mask:
            masked = True
        row = y - top
        if entry & 0x1000:
            row = rows * 8 - 1 - row
        for i in range(min(columns * 8, width - drawn)):
            if not masked and 0 <= left + i < width and not line[left + i][1]:
                column = columns * 8 - 1 - i if entry & 0x800 else i
                tile = (entry + (column >> 3) * rows + (row >> 3)) & 0x7FF
                line[left + i] = pixel(entry & 0xE000 | tile, column & 7, row & 7)
        drawn += columns * 8
        if drawn >= width:
            return line, True
    return line, False


# ---- PC Engine ----


def pce_colour(word):
    """The VCE's 0000000gggrrrbbb as Beetle PCE Fast shows it."""
    g, r, b = word >> 6 & 7, word >> 3 & 7, word & 7
    return rgb(r << 2 | r >> 1, g << 3 | g, b << 2 | b >> 1)


# As GENESIS_UNDRAWN, tested on a row of registers.bin (fields: README.md, "PC Engine")
PCE_UNDRAWN = (
    ("the display off", lambda row: not row[12] & 3),
    ("grayscale", lambda row: row[15] & 0x80),
    ("a dot clock other than 5.37 MHz", lambda row: row[15] & 3),
    ("four-colour background tiles", lambda row: row[14] & 0x03 == 0x03),
    ("four-colour sprites", lambda row: row[14] & 0x0C == 0x04),
    ("a display width other than 256", lambda row: row[6] & 0x7F != 31),
)


def pc_engine(files, width, height):
    lines = Lines(files, height, "<")
    sat = words(files["sat.bin"], "<")
    registers = words(files["registers.bin"], "<")
    if len(registers) != height * 16:
        raise ValueError("registers.bin doesn't have a row per screenshot row")
    sprites = [sat[i : i + 4] for i in range(0, 256, 4)]
    memories = {}
    picture = []
    for y, at in enumerate(range(0, len(registers), 16)):
        row = registers[at : at + 16]
        refuse_undrawn(PCE_UNDRAWN, row)
        key = lines.counts[y][:2]
        if key not in memories:
            palette = lines.memory("palette.bin", 0, y)
            colours = [pce_colour(word) for word in words(palette, "<")]
            memories[key] = colours, words(lines.memory("vram.bin", 1, y), "<")
        colours, vram = memories[key]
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
            elif not flags & 1:  # with the background off, the border colour shows
                index = 256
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

# Each console's drawing function, and the files it reads
SYSTEMS = {
    "Genesis": (genesis, ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")),
    "PC Engine": (pc_engine, ("vram.bin", "palette.bin", "sat.bin", "registers.bin")),
}
# What a perLine=yes dump adds, by console
PER_LINE = {
    "Genesis": ("line-registers.bin", "line-writes.bin", "palette-writes.bin", "vram-writes.bin",
                "vsram-writes.bin"),
    "PC Engine": ("line-writes.bin", "palette-writes.bin", "vram-writes.bin"),
}


def differences(dump):
    """The (x, y) of every screenshot pixel that the dump's memory doesn't reproduce."""
    info = dict(
        line.partition("=")[::2]
        for line in (dump / "info.txt").read_text(encoding="utf-8").splitlines()
    )
    console = info.get("console")
    if console not in SYSTEMS:
        raise ValueError(f"can't draw console {console!r}, only {', '.join(SYSTEMS)}")
    draw, names = SYSTEMS[console]
    if info.get("perLine") == "yes":
        names += PER_LINE[console]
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
        print(f"  in x {min(xs)} to {max(xs)}, y {min(ys)} to {max(ys)}: the memory isn't what was drawn")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
