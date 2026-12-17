#!/usr/bin/env python3
"""Checks that a game harness frame dump (`gth dump`) matches its own screenshot.

    tools/dump/check-scene.py DUMP_DIR

This redraws the frame from the dump and compares every pixel. A perLine=yes dump (formatVersion 2)
says what each line was drawn with: its registers, and the memory with the writes made before it.
A perLine=no dump holds only the frame's end, so if the game changed video memory, colours or
registers while the picture was drawn, it can't reproduce the picture, and no renderer could match
it as a scene.

It draws what plain frames use. Genesis and Sega CD: planes A and B, scrolled as a whole, per
line or per cell, the window, sprites with their per-line limits and masking, and shadow/highlight.
PC Engine and PC Engine CD: the background and sprites with the 16-per-line limit. SNES, as Snes9x
draws it: backgrounds in modes 0, 1, 3 and 7 (with mosaic and 16 x 16 tiles), sprites with their
32-sprite and 34-tile limits and priority rotation, the windows, and colour math with Snes9x's
rounding, compared at 5 bits a channel. A dump whose registers turn on something else is refused by name,
whatever its picture looks like: GENESIS_UNDRAWN, PCE_UNDRAWN and SNES_UNDRAWN list what is refused,
and a SNES picture 512 pixels wide (high resolution) is refused too.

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


# The brightness of a pixel, when shadow/highlight is on
SHADOW, NORMAL, HIGHLIGHT = range(3)


def genesis_colour(word, brightness=NORMAL):
    """CRAM's 0000BBB0GGG0RRR0 as Genesis Plus GX shows it: channel c is the 4-bit level 2c, or c in
    shadow and c + 7 highlighted."""
    r, g, b = ((c, c * 2, c + 7)[brightness] for c in (word >> 1 & 7, word >> 5 & 7, word >> 9 & 7))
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
    cram = words(lines.memory("cram.bin", 0, y), ">")
    colours = [[genesis_colour(word, brightness) for word in cram] for brightness in range(3)]
    shadows = bool(reg[12] & 0x08)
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
            # Back to front: the backdrop, low-priority B and A, then the high-priority ones
            index, in_front = reg[7] & 63, False
            for priority in (0, 1):
                for layer in (b, a):
                    if layer[1] and layer[0] == priority:
                        index, in_front = layer[1], bool(priority)
            # With shadow/highlight on, the planes are in shadow unless either one's tile there has
            # priority, be its pixel transparent or not
            brightness = SHADOW if shadows and not (a[0] or b[0]) else NORMAL
            priority, sprite = line[x]
            if sprite and (priority or not in_front):
                # Colours 14 and 15 of palette 3 aren't drawn, but brighten or shadow what is behind.
                # Colour 14 of the others is never in shadow, nor is a sprite with priority.
                if shadows and sprite == 62:
                    brightness += 1
                elif shadows and sprite == 63:
                    brightness = SHADOW
                else:
                    index = sprite
                    if priority or sprite & 15 == 14:
                        brightness = NORMAL
            out += colours[brightness][index]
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


# ---- Super Nintendo ----

SNES_FIELDS = (
    "INIDISP OBSEL OAMADD BGMODE MOSAIC BG1SC BG2SC BG3SC BG4SC BG12NBA BG34NBA "
    "BG1HOFS BG1VOFS BG2HOFS BG2VOFS BG3HOFS BG3VOFS BG4HOFS BG4VOFS "
    "M7SEL M7A M7B M7C M7D M7X M7Y M7HOFS M7VOFS W12SEL W34SEL WOBJSEL WH0 WH1 WH2 WH3 "
    "WBGLOG WOBJLOG TM TS TMW TSW CGWSEL CGADSUB COLDATA SETINI"
).split()
# The background modes drawn, and each background's bits a pixel
SNES_BPP = {0: (2, 2, 2, 2), 1: (4, 4, 2), 3: (8, 4), 7: (8,)}
# OBSEL's sprite sizes: (width, height) of the small and the large ones
SPRITE_SIZES = (
    ((8, 8), (16, 16)), ((8, 8), (32, 32)), ((8, 8), (64, 64)), ((16, 16), (32, 32)),
    ((16, 16), (64, 64)), ((32, 32), (64, 64)), ((16, 32), (32, 64)), ((16, 32), (32, 32)),
)
SPRITES, BACKDROP = 4, 5  # Layers 0 to 3 are the backgrounds

# As GENESIS_UNDRAWN, tested on each row of registers.bin (a dict of SNES_FIELDS)
SNES_UNDRAWN = (
    ("background mode 2, 4, 5 or 6", lambda r: r["BGMODE"] & 7 not in SNES_BPP),
    ("interlace", lambda r: r["SETINI"] & 0x01),
    ("sprite interlace", lambda r: r["SETINI"] & 0x02),
    ("239 lines", lambda r: r["SETINI"] & 0x04),
    ("pseudo-hires", lambda r: r["SETINI"] & 0x08),
    ("Mode 7's EXTBG", lambda r: r["SETINI"] & 0x40),
    ("direct colour", lambda r: r["CGWSEL"] & 1 and r["BGMODE"] & 7 in (3, 7)),
)


def snes_order(mode, bg3_in_front):
    """The (layer, priority) pairs of a mode, back to front (the strings are front to back)."""
    order = {
        0: "S3 1H 2H S2 1L 2L S1 3H 4H S0 3L 4L",
        1: "3H S3 1H 2H S2 1L 2L S1 S0 3L" if bg3_in_front else "S3 1H 2H S2 1L 2L S1 3H S0 3L",
        3: "S3 1H S2 2H S1 1L S0 2L",
        7: "S3 S2 S1 1L S0",
    }[mode]
    return [
        (SPRITES, int(c[1])) if c[0] == "S" else (int(c[0]) - 1, int(c[1] == "H"))
        for c in reversed(order.split())
    ]


def snes_planes(vram, address, bpp, cache):
    """The 8 pixels of a tile row whose first plane pair is at word `address`, left to right."""
    key = address, bpp
    if key not in cache:
        words_ = [vram[(address + plane * 4) & 0x7FFF] for plane in range(0, bpp, 2)]
        cache[key] = [
            sum(((w >> 7 - x & 1) | (w >> 15 - x & 1) << 1) << 2 * i for i, w in enumerate(words_))
            for x in range(8)
        ]
    return cache[key]


def snes_background(vram, r, n, row, cache):
    """Background n's (pixel value, colour index, priority) at each of the 256 columns."""
    mode = r["BGMODE"] & 7
    bpp = SNES_BPP[mode][n]
    screen = r[f"BG{n + 1}SC"]
    names = (r["BG12NBA"] if n < 2 else r["BG34NBA"]) >> 4 * (n & 1) & 15
    size = 16 if r["BGMODE"] >> 4 + n & 1 else 8
    line, xs = row + 1, range(256)
    mosaic = r["MOSAIC"] >> 4
    if r["MOSAIC"] >> n & 1 and mosaic:
        xs = [x - x % (mosaic + 1) for x in xs]
        line = row - row % (mosaic + 1) + 1
    y = line + r[f"BG{n + 1}VOFS"]
    hofs, out = r[f"BG{n + 1}HOFS"], []
    for x in xs:
        x += hofs
        tx, ty = x // size, y // size
        at = (screen >> 2 << 10) + (tx & 31) + ((ty & 31) << 5)
        if screen & 1:
            at += (tx >> 5 & 1) << 10
        if screen & 2:
            at += (ty >> 5 & 1) << (11 if screen & 1 else 10)
        entry = vram[at & 0x7FFF]
        px = size - 1 - x % size if entry >> 14 & 1 else x % size
        py = size - 1 - y % size if entry >> 15 & 1 else y % size
        tile = (entry & 0x3FF) + (px >> 3) + ((py >> 3) << 4)
        value = snes_planes(vram, (names << 12) + (tile & 0x3FF) * bpp * 4 + (py & 7), bpp, cache)[px & 7]
        colour = value if bpp == 8 else value + (entry >> 10 & 7) * (1 << bpp) + (n * 32 if mode == 0 else 0)
        out.append((value, colour, entry >> 13 & 1))
    return out


def snes_mode7(vram, r, row):
    """As snes_background, for Mode 7's one background. The horizontal flip mirrors the whole line,
    and the mosaic's blocks are counted from the left before it: a block shows column 255 less its
    first."""
    def s13(v):
        return ((v & 0x1FFF) ^ 0x1000) - 0x1000

    def s16(v):
        return ((v & 0xFFFF) ^ 0x8000) - 0x8000

    def clip(v):
        return v | ~0x3FF if v & 0x2000 else v & 0x3FF

    y = row + 1
    if r["MOSAIC"] & 1:
        y -= row % ((r["MOSAIC"] >> 4) + 1)
    if r["M7SEL"] & 2:
        y = 255 - y
    a, b, c, d = (s16(r["M7" + k]) for k in "ABCD")
    cx, cy = s13(r["M7X"]), s13(r["M7Y"])
    h, v = clip(s13(r["M7HOFS"]) - cx), clip(s13(r["M7VOFS"]) - cy)
    base_x = ((a * h) & ~63) + ((b * v) & ~63) + ((b * y) & ~63) + (cx << 8)
    base_y = ((c * h) & ~63) + ((d * v) & ~63) + ((d * y) & ~63) + (cy << 8)
    block = (r["MOSAIC"] >> 4) + 1 if r["MOSAIC"] & 1 else 1
    out = []
    for x in range(256):
        x -= x % block
        if r["M7SEL"] & 1:
            x = 255 - x
        px, py = (base_x + a * x) >> 8, (base_y + c * x) >> 8
        outside = (px | py) & ~1023
        tile = vram[(py >> 3 & 127) << 7 | (px >> 3 & 127)] & 255
        if outside and r["M7SEL"] >> 6 == 3:
            tile = 0
        value = vram[tile << 6 | (py & 7) << 3 | px & 7] >> 8
        if outside and r["M7SEL"] >> 6 == 2:
            value = 0
        out.append((value, value, 0))
    return out


def snes_sprites(vram, oam, r, row, cache):
    """The row's sprite pixels: (colour index, priority) each, (0, -1) where there is none."""
    line = [(0, -1)] * 256
    first = (r["OAMADD"] >> 1) & 127 if r["OAMADD"] >> 15 else 0
    small_large = SPRITE_SIZES[r["OBSEL"] >> 5]
    found = []
    for k in range(128):
        i = (first + k) & 127
        high = oam[512 + i // 4] >> (i % 4 * 2) & 3
        x = oam[4 * i] - ((high & 1) << 8)
        width, height = small_large[high >> 1]
        dy = (row - oam[4 * i + 1]) & 255
        if dy < height and (x + width > 0 or x == -256):
            found.append((i, x, dy, width, height))
            if len(found) == 32:
                break
    tiles = []
    for i, x, dy, width, height in reversed(found):  # fetched from the last sprite in range on
        tile, attributes = oam[4 * i + 2], oam[4 * i + 3]
        if attributes & 0x80:
            dy = height - 1 - dy if width == height else dy // width * width + width - 1 - dy % width
        base = ((r["OBSEL"] & 7) << 13) + ((((r["OBSEL"] >> 3) & 3) + 1) << 12 if attributes & 1 else 0)
        for s in range(width // 8):
            # Tiles outside the picture aren't fetched, but Snes9x takes all of a sprite's at X -256
            # from the line's 34, though none shows (SetupOBJ counts them as if it were at X 0)
            if x == -256 or -8 < x + 8 * s < 256:
                column = width // 8 - 1 - s if attributes & 0x40 else s
                number = ((tile & 0xF0) + ((dy >> 3) << 4)) & 0xF0 | (tile + column) & 15
                tiles.append((x + 8 * s, base + number * 16 + (dy & 7), attributes))
    for x, address, attributes in tiles[:34]:
        pixels = snes_planes(vram, address, 4, cache)
        for i in range(8):
            value = pixels[7 - i if attributes & 0x40 else i]
            if value and 0 <= x + i < 256:
                line[x + i] = 128 + (attributes >> 1 & 7) * 16 + value, attributes >> 4 & 3
    return line


def snes_window(r, layer):
    """Whether each column is inside layer's window (BACKDROP: the colour window)."""
    select = (r["W12SEL"], r["W34SEL"], r["WOBJSEL"])[layer // 2] >> 4 * (layer & 1) & 15
    logic = (r["WBGLOG"] >> 2 * layer if layer < 4 else r["WOBJLOG"] >> 2 * (layer - 4)) & 3
    windows = [
        [(r[f"WH{2 * k}"] <= x <= r[f"WH{2 * k + 1}"]) != bool(select >> 2 * k & 1) for x in range(256)]
        for k in (0, 1)
        if select >> 2 * k + 1 & 1
    ]
    if not windows:
        return [False] * 256
    if len(windows) == 1:
        return windows[0]
    return [
        (a or b, a and b, a != b, a == b)[logic] for a, b in zip(*windows)
    ]


def snes_region(setting, inside):
    """Whether one of CGWSEL's 2-bit settings applies at a column: never, outside the colour window,
    inside it, or always."""
    return (False, not inside, inside, True)[setting]


def snes_row(vram, cgram, oam, r, row, cache):
    """A row's colours as 5-bit (red, green, blue), with Snes9x's colour math: it dims both
    colours to the brightness first, rounding each, clips a sum at the dimmed white, and before
    halving a difference clears the subtracted colour's lowest red and blue bit (the harness's
    docs/dump.md, "Super Nintendo"). Its greens have a sixth bit, a copy of the top one, which
    carries into a halved sum where both greens are 16 or more (COLOR_ADD::fn1_2 in its gfx.h)."""
    mode = r["BGMODE"] & 7
    brightness = r["INIDISP"] & 15

    def dim(colour):
        return tuple(round(c * brightness / 15) for c in colour)

    def rgb(word):
        return dim((word & 31, word >> 5 & 31, word >> 10 & 31))

    sprites = snes_sprites(vram, oam, r, row, cache)
    layers = {}

    def screen(enabled, windowed):
        colours, sources = [0] * 256, [BACKDROP] * 256
        for layer, priority in snes_order(mode, r["BGMODE"] >> 3 & 1):
            if not enabled >> layer & 1:
                continue
            if layer == SPRITES:
                pixels = [(c, 1) if p == priority else (0, 0) for c, p in sprites]
            else:
                if layer not in layers:
                    layers[layer] = (
                        snes_mode7(vram, r, row) if mode == 7 else snes_background(vram, r, layer, row, cache)
                    )
                pixels = [(c, 1) if v and p == priority else (0, 0) for v, c, p in layers[layer]]
            hidden = snes_window(r, layer) if windowed >> layer & 1 else [False] * 256
            for x, (colour, shown) in enumerate(pixels):
                if shown and not hidden[x]:
                    colours[x], sources[x] = colour, layer
        return colours, sources

    main, main_sources = screen(r["TM"], r["TMW"])
    sub, sub_sources = screen(r["TS"], r["TSW"])
    fixed = rgb(r["COLDATA"])
    white = dim((31, 31, 31))
    colour_window = snes_window(r, BACKDROP)

    out = []
    for x in range(256):
        clipped = snes_region(r["CGWSEL"] >> 6 & 3, colour_window[x])
        prevented = snes_region(r["CGWSEL"] >> 4 & 3, colour_window[x])
        a = (0, 0, 0) if clipped else rgb(cgram[main[x]])
        source = main_sources[x]
        math = r["CGADSUB"] >> min(source, BACKDROP) & 1 and not prevented
        if source == SPRITES and main[x] < 192:  # sprite palettes 0 to 3 take no colour math
            math = False
        if not math:
            out.append(a)
            continue
        if r["CGWSEL"] & 2:  # the sub screen, or the fixed colour where it shows the backdrop
            halve = sub_sources[x] != BACKDROP
            b = rgb(cgram[sub[x]]) if halve else fixed
        else:
            halve, b = True, fixed
        halve = halve and not clipped and r["CGADSUB"] & 64
        if r["CGADSUB"] & 128:
            if halve:
                b = (b[0] & ~1, b[1], b[2] & ~1)
            v = [max(p - q, 0) for p, q in zip(a, b)]
        else:
            v = [p + q for p, q in zip(a, b)]
            if halve:
                v[1] += (a[1] & b[1]) >> 4  # The carry from the greens' sixth bits
        out.append(tuple(c >> 1 for c in v) if halve else tuple(min(c, w) for c, w in zip(v, white)))
    return out


def snes(files, width, height):
    registers = files["registers.bin"]
    if len(registers) != height * 90:
        raise ValueError("registers.bin doesn't have a row per screenshot row")
    if width != 256:
        raise ValueError(f"the picture is {width} wide: high resolution, which this check doesn't draw")
    lines = Lines(files, height, "<")
    memories, cache = {}, {}
    picture = []
    for row in range(height):
        r = dict(zip(SNES_FIELDS, struct.unpack_from("<45H", registers, row * 90)))
        if r["INIDISP"] & 0x80:  # forced blank: black, whatever the other registers hold
            picture.append(bytes(width * 3))
            continue
        refuse_undrawn(SNES_UNDRAWN, r)
        counts = lines.counts[row]
        key = counts[0], counts[1], counts[3]
        if key not in memories:
            if counts[1] not in {k[1] for k in memories}:
                cache.clear()  # decoded tiles of other VRAM
            memories[key] = (
                words(lines.memory("vram.bin", 1, row), "<"),
                words(lines.memory("cgram.bin", 0, row), "<"),
                lines.memory("oam.bin", 3, row),
            )
        out = bytearray()
        for colour in snes_row(*memories[key], r, row, cache):
            out += bytes(c << 3 | c >> 2 for c in colour)
        picture.append(bytes(out))
    return picture


# ---- The check ----

# Each console's drawing function, the files it reads, and the bits of each 8-bit channel compared:
# Snes9x keeps a sixth bit of green through its colour math, so SNES pixels are compared at the
# PPU's own 5 bits a channel.
SYSTEMS = {
    "Genesis": (genesis, ("vram.bin", "cram.bin", "vsram.bin", "registers.bin"), 0xFF),
    "PC Engine": (pc_engine, ("vram.bin", "palette.bin", "sat.bin", "registers.bin"), 0xFF),
    "SNES": (snes, ("vram.bin", "cgram.bin", "oam.bin", "registers.bin"), 0xF8),
}
# What a perLine=yes dump adds, by console
PER_LINE = {
    "Genesis": ("line-registers.bin", "line-writes.bin", "palette-writes.bin", "vram-writes.bin",
                "vsram-writes.bin"),
    "PC Engine": ("line-writes.bin", "palette-writes.bin", "vram-writes.bin"),
    "SNES": ("line-writes.bin", "cgram-writes.bin", "vram-writes.bin", "oam-writes.bin"),
}
# A CD game draws with its console's video chips, and its dump has the same files. Sega CD dumps have
# two more, of the CD unit's own memory, which the picture isn't drawn from.
for by_console in (SYSTEMS, PER_LINE):
    by_console["PC Engine CD"] = by_console["PC Engine"]
    by_console["Sega CD"] = by_console["Genesis"]


def differences(dump):
    """The (x, y) of every screenshot pixel that the dump's memory doesn't reproduce."""
    info = dict(
        line.partition("=")[::2]
        for line in (dump / "info.txt").read_text(encoding="utf-8").splitlines()
    )
    console = info.get("console")
    if console not in SYSTEMS:
        raise ValueError(f"can't draw console {console!r}, only {', '.join(SYSTEMS)}")
    draw, names, bits = SYSTEMS[console]
    if info.get("perLine") == "yes":
        names += PER_LINE[console]
    width, height, screenshot = read_png((dump / "screenshot.png").read_bytes())
    picture = draw({name: (dump / name).read_bytes() for name in names}, width, height)
    if bits != 0xFF:
        table = bytes(i & bits for i in range(256))
        picture = [line.translate(table) for line in picture]
        screenshot = [line.translate(table) for line in screenshot]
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
