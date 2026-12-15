#!/usr/bin/env python3
"""Checks dumps of the test ROMs: made by mesen-dump.lua (snes, pce; run by check.sh), or by the
game harness's `gth dump --rom` (gth-genesis, gth-pce, gth-snes; run by harness-check.sh).

    check.py snes <dump-dir>
    check.py pce <dump-dir>
    check.py gth-genesis <dump-dir>
    check.py gth-pce <dump-dir>
    check.py gth-snes <dump-dir>

The expected values follow from what snes-test.s, pce-test.s and genesis-test-rom.rkt write; see
their header comments. A `gth dump` of formatVersion 2 says what each line was drawn with: the
memory at the display's start, the writes after it, and each line's registers (the harness's
docs/dump.md, "Mid-frame changes").
"""

import struct
import sys
import zlib

SNES_REGISTERS = (
    "INIDISP OBSEL OAMADD BGMODE MOSAIC BG1SC BG2SC BG3SC BG4SC BG12NBA BG34NBA "
    "BG1HOFS BG1VOFS BG2HOFS BG2VOFS BG3HOFS BG3VOFS BG4HOFS BG4VOFS "
    "M7SEL M7A M7B M7C M7D M7X M7Y M7HOFS M7VOFS "
    "W12SEL W34SEL WOBJSEL WH0 WH1 WH2 WH3 WBGLOG WOBJLOG "
    "TM TS TMW TSW CGWSEL CGADSUB COLDATA SETINI"
).split()
PCE_REGISTERS = (
    "CR RCR BXR BYR MWR HSR HDR VPR VDW VCR SCROLL_X SCROLL_Y FLAGS LINE MWR_LATCHED VCE_CR"
).split()

failures = []


def expect(what, actual, expected):
    if actual != expected:
        failures.append(f"{what}: got {actual!r}, expected {expected!r}")


def read(directory, name):
    with open(f"{directory}/{name}", "rb") as f:
        return f.read()


def rows(data, names):
    size = 2 * len(names)
    if len(data) % size:
        failures.append(f"registers.bin is {len(data)} bytes, not a multiple of {size}")
        return []
    fmt = "<" + "H" * len(names)
    return [dict(zip(names, struct.unpack(fmt, data[i:i + size]))) for i in range(0, len(data), size)]


def palette_writes(directory, name, meta):
    """Returns the rows of a palette writes file as (line, dot, index, value) tuples."""
    data = read(directory, name)
    expect(f"{name} size", len(data), 8 * int(meta.get("paletteWrites", ["-1"])[0]))
    return [struct.unpack("<4H", data[i:i + 8]) for i in range(0, len(data) - len(data) % 8, 8)]


def png(data):
    """Returns (width, height, rows of (r, g, b) tuples) for an 8-bit RGB PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, header = 8, b"", None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        if zlib.crc32(kind + body) != crc:
            raise ValueError(f"bad CRC in {kind!r}")
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    width, height, depth, colour, _, _, interlace = header
    if (depth, colour, interlace) != (8, 2, 0):
        raise ValueError("not 8-bit RGB")
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    if len(raw) != stride * height:
        raise ValueError("wrong image data size")
    image = []
    for y in range(height):
        line = raw[y * stride:(y + 1) * stride]
        if line[0] != 0:
            raise ValueError("unexpected filter type")
        image.append([tuple(line[1 + x * 3:4 + x * 3]) for x in range(width)])
    return width, height, image


def edges(line):
    """x positions where a row's colour changes."""
    return [x for x in range(1, len(line)) if line[x] != line[x - 1]]


def info(directory):
    entries = {}
    for line in read(directory, "info.txt").decode().splitlines():
        key, _, value = line.partition("=")
        entries.setdefault(key, []).append(value)
    return entries


def horizontal_edges(image, first, last, scroll_x, starts_tile_row, width=40):
    """Checks that, from row first + 1 to last, a row's left edge (x < width, where no sprite
    is) differs from the row above exactly when the row starts a new row of background tiles.
    Rows whose horizontal scroll differs from the row above are skipped."""
    for y in range(first + 1, last + 1):
        if scroll_x[y] != scroll_x[y - 1]:
            continue
        expect(f"screenshot row {y} starts a tile row", image[y][:width] != image[y - 1][:width], starts_tile_row(y))


# The values snes-test.s writes to the registers that don't change down the screen.
SNES_FIXED = {
    "OBSEL": 0x59, "OAMADD": 0x8005, "BGMODE": 0xE9, "MOSAIC": 0x5E,
    "BG1SC": 0x10, "BG2SC": 0x21, "BG3SC": 0x32, "BG4SC": 0x43, "BG12NBA": 0x30, "BG34NBA": 0x54,
    "BG2HOFS": 0x123, "BG2VOFS": 0x045, "BG3HOFS": 0x067, "BG3VOFS": 0x189, "BG4HOFS": 0x0AB, "BG4VOFS": 0x1CD,
    "M7SEL": 0xC3, "M7A": 0x1234, "M7B": 0x8765, "M7C": 0x0F0F, "M7D": 0xF00D, "M7X": 0x1F00, "M7Y": 0x0123,
    "W12SEL": 0xB4, "W34SEL": 0x7D, "WOBJSEL": 0xE6, "WH0": 0x12, "WH1": 0x34, "WH2": 0x56, "WH3": 0x78,
    "WBGLOG": 0x1B, "WOBJLOG": 0x09, "TS": 0x0A, "TMW": 0x06, "TSW": 0x13, "CGWSEL": 0x33, "CGADSUB": 0xD5,
    "SETINI": 0x42,
}


def check_snes(directory, last_line_before_irq=112):
    """mesen-dump.lua's dump of snes-test.s. The V-IRQ handler's TM and COLDATA writes show from the
    line after `last_line_before_irq` (check_gth_snes: another core's timing)."""
    meta = info(directory)
    expect("console", meta.get("console"), ["SNES"])
    expect("warnings", meta.get("warning"), None)
    vram = read(directory, "vram.bin")
    expect("vram.bin size", len(vram), 65536)
    cgram = read(directory, "cgram.bin")
    expect("cgram.bin size", len(cgram), 512)
    oam = read(directory, "oam.bin")
    expect("oam.bin size", len(oam), 544)
    # Sprite 3 has x bit 9 set in the high table (bits 6-7 of byte 512: sprite 3's x9 and size).
    expect("OAM sprite 0", oam[0:4], bytes([40, 40, 1, 0x30]))
    expect("OAM high table byte 0 (sprite 3 x bit 9)", oam[512] & 0x40, 0x40)

    # The frame counter, as the NMI handler wrote it to VRAM word $7000 in forced blank on line 3.
    # The memory is from the first displayed line (9), so it must be this frame's.
    c = vram[0xE000]
    expect("VRAM word $7000", vram[0xE000:0xE002], bytes([c, c]))
    expect("colour 200", cgram[400:402], bytes([c, c & 0x7F]))
    expect("frame counter is running", c >= 5, True)

    # HDMA channel 2 writes colour 0 in the H-blank before each line: $5A5A for lines 1-9 (on
    # scanline 0, before the first displayed line), then line * $41 for lines 10 to 224, which
    # come after the memory snapshot and must all be logged, on the scanline before.
    expect("colour 0 at the first displayed line", cgram[0:2], struct.pack("<H", 0x5A5A))
    writes = palette_writes(directory, "cgram-writes.bin", meta)
    expect("CGRAM writes (line, index, value)", [(w[0], w[2], w[3]) for w in writes],
           [(line - 1, 0, line * 0x41) for line in range(10, 225)])
    # HDMA starts at H = 1104 master clocks (dot 276) and reaches CGDATA after its first
    # transfers, so every write must be at dot 277 or later: from the next line on (README).
    for w in writes:
        expect(f"CGRAM write on scanline {w[0]} at dot {w[1]} from dot 277", 277 <= w[1] <= 339, True)
    if writes:
        print(f"snes: CGRAM write dots {min(w[1] for w in writes)}-{max(w[1] for w in writes)}")

    regs = rows(read(directory, "registers.bin"), SNES_REGISTERS)
    expect("rows", len(regs), 224)
    if len(regs) != 224:
        return
    for i, row in enumerate(regs):
        line = i + 1
        for name, value in SNES_FIXED.items():
            expect(f"row {i} {name}", row[name], value)
        # HDMA writes hscroll = entry * 4 every 8 lines, during the H-blank before the line, and
        # INIDISP: forced blank on lines 1-8.
        expect(f"row {i} BG1HOFS", row["BG1HOFS"], min((line - 1) // 8, 27) * 4)
        expect(f"row {i} INIDISP", row["INIDISP"], 0x8F if line <= 8 else 0x0F)
        # $210D/$210E also set the Mode 7 scroll, from the same writes, but with 13 bits.
        expect(f"row {i} M7HOFS", row["M7HOFS"], row["BG1HOFS"])
        expect(f"row {i} BG1VOFS", row["BG1VOFS"], 0x300 | c)
        expect(f"row {i} M7VOFS", row["M7VOFS"], 0x1F00 | c)
        # The V-IRQ at line 112 runs during that line, after its first pixel: Mesen's dump rounds
        # the write to the next line.
        before = line <= last_line_before_irq
        expect(f"row {i} TM", row["TM"], 0x11 if before else 0x01)
        expect(f"row {i} COLDATA", row["COLDATA"], 0x0000 if before else 0x001F)  # red 31, as BGR555

    width, height, image = png(read(directory, "screenshot.png"))
    expect("screenshot size", (width, height), (256, 224))
    if (width, height) != (256, 224):
        return
    for y in range(8):
        expect(f"screenshot row {y} (forced blank) is blank", edges(image[y]), [])
    # The checkerboard's columns move with BG1HOFS, and its rows with BG1VOFS (which changes every
    # frame), so the screenshot must be of the same frame as the register rows.
    for y in (8, 100, 111, 112, 200):
        shift = regs[y]["BG1HOFS"] % 8
        expect(f"screenshot row {y} first edge", edges(image[y])[:1], [8 - shift])
    # Scanline y + 1 shows background line y + 1 + vscroll.
    horizontal_edges(image, 8, 223, [row["BG1HOFS"] for row in regs],
                     lambda y: (y + 1 + regs[y]["BG1VOFS"]) % 8 == 0)


def check_pce(directory):
    meta = info(directory)
    expect("console", meta.get("console"), ["PC Engine"])
    vram = read(directory, "vram.bin")
    expect("vram.bin size", len(vram), 65536)
    palette = read(directory, "palette.bin")
    expect("palette.bin size", len(palette), 1024)
    sat = read(directory, "sat.bin")
    expect("sat.bin size", len(sat), 512)
    expect("SAT sprite 0 nonzero", any(sat[0:8]), True)

    # The frame counter, as the vertical-blank handler wrote it to VRAM word $7000 and colour 100
    # after the frame started. The memory is from the first displayed line, so it must be this
    # frame's. The raster handler writes it to $7001 during the frame, so the dump holds the
    # previous frame's value there, and warns. The handler writes the next frame's counter to
    # $7002 in this frame's vertical blank, which must neither show nor warn.
    c = vram[0xE000]
    expect("VRAM word $7000", vram[0xE000:0xE002], bytes([c, c]))
    expect("VRAM word $7001", vram[0xE002:0xE004], bytes([(c - 1) & 0xFF] * 2))
    expect("VRAM word $7002", vram[0xE004:0xE006], bytes([c, c]))
    expect("colour 100", palette[200:202], bytes([c, 0]))
    expect("frame counter is running", c >= 3, True)
    # Colour 3 is restored in vertical blank, then the raster handler writes c, then $100 | c,
    # one byte at a time. The interrupt comes at the end of display line 99 (for line 100), and
    # the handler reaches these writes after its VDC and VRAM writes, in display line 100
    # (scanline 28 + 100). It then writes $0007 back through MPR1, which the log misses.
    expect("colour 3 at the first displayed line", palette[6:8], struct.pack("<H", 0x0007))
    writes = palette_writes(directory, "palette-writes.bin", meta)
    expect("palette writes (line, index, value)", [(w[0], w[2], w[3]) for w in writes],
           [(128, 3, c), (128, 3, 0x100 | c)])
    expect("palette writes in order", len(writes) == 2 and writes[0][1] < writes[1][1], True)
    # VCE_CR's dot clock is 5.37 MHz (divider 4): 341 dots a line, screenshot column = dot - 48.
    for w in writes:
        expect(f"palette write at dot {w[1]} within the line", 0 <= w[1] <= 1364 // 4, True)
    print(f"pce: palette write dots {[w[1] for w in writes]} (screenshot columns {[w[1] - 48 for w in writes]})")
    missed = sum(a != b for a, b in zip(struct.pack("<H", 0x100 | c), struct.pack("<H", 0x0007)))
    expect("warnings", meta.get("warning"), [
        "vram.bin changed in 2 bytes after the first displayed line; the dump holds its state from the start of that line",
        f"palette.bin plus palette-writes.bin differs from the palette at the end of the display in {missed} bytes"])

    regs = rows(read(directory, "registers.bin"), PCE_REGISTERS)
    expect("rows", len(regs), 242)
    if len(regs) != 242:
        return
    first = next((i for i, row in enumerate(regs) if row["FLAGS"] & 8), None)
    expect("first displayed row", first, 14)
    if first is None:
        return
    for i, row in enumerate(regs):
        expect(f"row {i} CR", row["CR"], 0x10DF)
        expect(f"row {i} RCR", row["RCR"], 164)
        expect(f"row {i} MWR", row["MWR"], 0xD9)
        expect(f"row {i} HSR", row["HSR"], 0x0202)
        expect(f"row {i} HDR", row["HDR"], 0x031F)
        expect(f"row {i} VPR", row["VPR"], 0x1A02)
        expect(f"row {i} VDW", row["VDW"], 0xDF)
        expect(f"row {i} VCR", row["VCR"], 0x03)
        # Mesen 2.1.1 doesn't latch the CG mode (bit 7); accept a version that does.
        expect(f"row {i} MWR_LATCHED", row["MWR_LATCHED"] in (0x59, 0xD9), True)
        expect(f"row {i} VCE_CR", row["VCE_CR"], 0x84)
        expect(f"row {i} FLAGS", row["FLAGS"], 0x0B if first <= i < first + 224 else 0x03)
        if first <= i < first + 224:
            line = i - first
            expect(f"row {i} LINE", row["LINE"], line)
            # The raster IRQ (RCR 164 = line 100) writes BXR = c + 12 and BYR = 0 during line 99,
            # so line 100 restarts the background at its row 1 and scrolls it by 12 more.
            expect(f"row {i} BXR", row["BXR"], c + 12 if line >= 99 else c)
            expect(f"row {i} BYR", row["BYR"], 0 if line >= 99 else c)
            expect(f"row {i} SCROLL_X", row["SCROLL_X"], c + 12 if line >= 100 else c)
            expect(f"row {i} SCROLL_Y", row["SCROLL_Y"], line - 99 if line >= 100 else line + c)

    width, height, image = png(read(directory, "screenshot.png"))
    expect("screenshot size", (width, height), (256, 242))
    if (width, height) != (256, 242):
        return
    expect("screenshot rows before the display are blank", edges(image[first - 1]), [])
    # The checkerboard's columns move with SCROLL_X and its rows with SCROLL_Y (both change every
    # frame), so the screenshot must be of the same frame as the register rows.
    for y in (first, first + 50, first + 99, first + 100, first + 200):
        shift = regs[y]["SCROLL_X"] % 8
        expect(f"screenshot row {y} first edge", edges(image[y])[:1], [8 - shift])
    expect("screenshot rows after the display are blank", edges(image[first + 224]), [])
    horizontal_edges(image, first, first + 223, [row["SCROLL_X"] for row in regs],
                     lambda y: regs[y]["SCROLL_Y"] % 8 == 0)


# info.txt's formatVersion that ppu reads: the harness raises it when a format changes (its
# docs/dump.md, "Format version"). Moving to a new one means checking every reader here against it:
# this file, check-scene.py, import-scene.py, import-animation.py and the renderers.
GTH_FORMAT_VERSION = "2"


# gth dump (harness-check.sh). Every mode checks info.txt's common keys: the format version, the
# core, a pinned build, the per-line files (the cores log every line), no warnings.
def gth_info(directory, console, core):
    meta = info(directory)
    expect("formatVersion", meta.get("formatVersion"), [GTH_FORMAT_VERSION])
    expect("console", meta.get("console"), [console])
    expect("core", meta.get("core"), [core])
    expect("pin is the cores.lock build", meta.get("pin", ["unpinned"])[0] not in ("", "unpinned"), True)
    expect("perLine", meta.get("perLine"), ["yes"])
    expect("warnings", meta.get("warning"), None)
    return meta


def gth_writes(directory, meta, name, key):
    """A writes file's rows as (line, dot, index, value), checked against info.txt's count."""
    data = read(directory, name)
    expect(f"{name} size", len(data), 8 * int(meta.get(key, ["-1"])[0]))
    return [struct.unpack_from("<4H", data, at) for at in range(0, len(data) - len(data) % 8, 8)]


def gth_line_writes(directory, meta):
    """line-writes.bin's rows: how many of each memory's writes each row was drawn with."""
    data = read(directory, "line-writes.bin")
    expect("line-writes.bin size", len(data), 8 * int(meta.get("rows", ["-1"])[0]))
    return [struct.unpack_from("<4H", data, at) for at in range(0, len(data) - len(data) % 8, 8)]


def genesis_word(data, i):
    return data[2 * i] << 8 | data[2 * i + 1]


def genesis_colours(cram):
    """The 64 CRAM colours as Genesis Plus GX outputs them: a normal channel c (0-7) is the
    4-bit level 2c, in RGB565 as 5 bits (level << 1 | level >> 3) or 6 bits (level << 2 |
    level >> 2), widened to 8 bits by repeating the top bits."""
    def five(c):
        level = c << 1
        v = level << 1 | level >> 3
        return v << 3 | v >> 2

    def six(c):
        level = c << 1
        v = level << 2 | level >> 2
        return v << 2 | v >> 4

    colours = set()
    for i in range(64):
        word = genesis_word(cram, i)  # 0000 BBB0 GGG0 RRR0
        colours.add((five((word >> 1) & 7), six((word >> 5) & 7), five((word >> 9) & 7)))
    return colours


# The registers genesis-test-rom.rkt writes (test-registers there)
GENESIS_REGISTERS = bytes([0x04, 0x44, 0x30, 0x3C, 0x07, 0x6C, 0x00, 0x21, 0x00, 0x00, 0xDF, 0x03,
                           0x81, 0x34, 0x00, 0x02, 0x11, 0x8A, 0x9C, 0x12, 0x34, 0x56, 0x78, 0x1A])


def check_gth_genesis(directory):
    """genesis-test-rom.rkt's ROM, or its --animated variant, which differs only in CRAM entry 1
    (any value; harness-check.sh compares two frames of it)."""
    meta = gth_info(directory, "Genesis", "genesis_plus_gx")
    expect("rows, rowBytes", [meta.get(k) for k in ("rows", "rowBytes")], [["224"], ["64"]])
    vram, cram = read(directory, "vram.bin"), read(directory, "cram.bin")
    vsram, registers = read(directory, "vsram.bin"), read(directory, "registers.bin")
    # The ROM writes nothing while the picture is drawn: every line has registers.bin, the scrolls
    # in VRAM's hscroll table and VSRAM, and no writes
    for name, key in (("palette-writes.bin", "paletteWrites"), ("vram-writes.bin", "vramWrites"),
                      ("vsram-writes.bin", "vsramWrites")):
        expect(name, gth_writes(directory, meta, name, key), [])
    expect("line-writes.bin rows", set(gth_line_writes(directory, meta)), {(0, 0, 0, 0)})
    hscroll = (GENESIS_REGISTERS[13] & 0x3F) << 10  # register 11 mode 3: a pair of words a line
    for y, row in enumerate(rows(read(directory, "line-registers.bin"), list(range(32)))):
        scrolls = [genesis_word(vram, hscroll // 2 + y * 2 + k) for k in (0, 1)]
        scrolls += [genesis_word(vsram, k) for k in (0, 1)]
        expect(f"line-registers.bin row {y}", [row[i] for i in range(32)],
               list(GENESIS_REGISTERS) + scrolls + [0] * 4)
    expect("vram.bin", vram, b"".join(((i * 0x0103) & 0xFFFF).to_bytes(2, "big") for i in range(32768)))
    expected_cram = [(i * 0x0246) & 0x0EEE for i in range(64)]
    expect("cram.bin size", len(cram), 128)
    expect("cram.bin (all but entry 1)", [genesis_word(cram, i) for i in range(64) if i != 1],
           [w for i, w in enumerate(expected_cram) if i != 1])
    expect("vsram.bin", vsram, b"".join(((i * 0x0135) & 0x07FF).to_bytes(2, "big") for i in range(40)))
    expect("registers.bin", registers, GENESIS_REGISTERS)
    width, height, image = png(read(directory, "screenshot.png"))
    expect("screenshot size", (width, height), (320, 224))
    palette = genesis_colours(cram)
    stray = sorted({p for row in image for p in row} - palette)
    expect("screenshot colours not in CRAM", stray[:5], [])
    # The ROM's tiles draw from every palette line: a blank or one-colour frame isn't it
    used = len({p for row in image for p in row})
    expect("at least 16 colours in the screenshot", used >= 16, True)


def check_gth_pce(directory):
    """pce-test.s as each line was drawn: the memory at the display's start, the raster handler's
    writes on line 100 (VDC line 128), and each row's registers."""
    meta = gth_info(directory, "PC Engine", "mednafen_pce_fast")
    expect("framing options", meta.get("coreOptions"),
           ["pce_fast_initial_scanline=0,pce_fast_last_scanline=241"])
    expect("firstLine, rows, rowBytes", [meta.get(k) for k in ("firstLine", "rows", "rowBytes")],
           [["14"], ["242"], ["32"]])
    vram, palette = read(directory, "vram.bin"), read(directory, "palette.bin")
    sat = read(directory, "sat.bin")
    expect("sizes", (len(vram), len(palette), len(sat)), (65536, 1024, 512))
    c = vram[0xE000]
    expect("frame counter is running", c >= 3, True)
    # $7000 and colour 100 from vertical blank, this frame's; the raster handler's $7001 comes later
    expect("VRAM word $7000", vram[0xE000:0xE002], bytes([c, c]))
    expect("VRAM word $7001", vram[0xE002:0xE004], bytes([(c - 1) & 0xFF] * 2))
    expect("VRAM word $7002", vram[0xE004:0xE006], bytes([c, c]))
    expect("colour 100", palette[200:202], bytes([c, 0]))
    expect("colour 3", palette[6:8], struct.pack("<H", 0x0007))
    expect("SAT sprite 0 nonzero", any(sat[0:8]), True)
    # The raster handler, on VDC line 128: VRAM word $7001, and colour 3 a byte at a time, then put
    # back through MPR1. Only writes that change a value are logged.
    vram_writes = gth_writes(directory, meta, "vram-writes.bin", "vramWrites")
    expect("VRAM writes (line, index, value)", [(w[0], w[2], w[3]) for w in vram_writes],
           [(128, 0x7001, c << 8 | c)])
    values, colour = [], 0x0007
    for value in (c, 0x100 | c, 0x107, 0x0007):
        if value != colour:
            values.append(value)
        colour = value
    writes = gth_writes(directory, meta, "palette-writes.bin", "paletteWrites")
    expect("palette writes (line, index, value)", [(w[0], w[2], w[3]) for w in writes],
           [(128, 3, value) for value in values])

    regs = rows(read(directory, "registers.bin"), PCE_REGISTERS)
    expect("rows", len(regs), 242)
    if len(regs) != 242:
        return
    first = next((i for i, row in enumerate(regs) if row["FLAGS"] & 8), None)
    expect("first displayed row", first, 14)
    if first is None:
        return
    counts = gth_line_writes(directory, meta)
    for i, row in enumerate(regs):
        shown = first <= i < first + 224
        line = i - first if shown else 0
        for name, value in (("CR", 0x10DF), ("RCR", 164), ("MWR", 0xD9), ("HSR", 0x0202),
                            ("HDR", 0x031F), ("VPR", 0x1A02), ("VDW", 0xDF), ("VCR", 0x03),
                            ("FLAGS", 0x0B if shown else 0x03), ("LINE", line),
                            ("MWR_LATCHED", 0xD9), ("VCE_CR", 0x84)):
            expect(f"row {i} {name}", row[name], value)
        # The raster interrupt comes on line 99 and writes BXR = c + 12 and BYR = 0, so line 101
        # on draws background row 1 on (pce_fast restarts the rows at each BYR byte, and the second
        # lands after line 100 is drawn). Line 100 has the new BXR, and the new BYR only when the
        # handler's write beat its render point, which varies with the frame. Rows outside the
        # display have the first displayed line's registers.
        scroll = [c + 12, 0, c + 12, line - 100] if line > 100 else [c, c, c, c + line]
        if line == 100:
            scroll = [c + 12, 0, c + 12, 1] if row["BYR"] == 0 else [c + 12, c, c + 12, c + 100]
        if not shown:
            scroll = [c, c, c, c]
        expect(f"row {i} BXR, BYR, SCROLL_X, SCROLL_Y",
               [row[k] for k in ("BXR", "BYR", "SCROLL_X", "SCROLL_Y")], scroll)
        # The writes come after line 100 is drawn; a line outside the display has none
        drawn = (len(writes), 1, 0, 0) if shown and line > 100 else (0, 0, 0, 0)
        if i < len(counts):
            expect(f"line-writes.bin row {i}", counts[i], drawn)

    width, height, image = png(read(directory, "screenshot.png"))
    expect("screenshot size", (width, height), (256, 242))
    if (width, height) != (256, 242):
        return
    expect("screenshot rows before the display are blank", edges(image[first - 1]), [])
    expect("screenshot rows after the display are blank", edges(image[first + 224]), [])
    # The checkerboard moves every frame, so this pairs the screenshot with this frame's rows. Its
    # colour changes with each row of tiles, so where SCROLL_Y jumps (line 100 or 101), a row
    # differs from the one above when it is an odd number of tile rows away.
    for y in (first, first + 50, first + 99, first + 100, first + 200):
        expect(f"screenshot row {y} first edge", edges(image[y])[:1], [8 - regs[y]["SCROLL_X"] % 8])
    tile_row = [row["SCROLL_Y"] >> 3 for row in regs]
    horizontal_edges(image, first, first + 223, [row["SCROLL_X"] for row in regs],
                     lambda y: (tile_row[y] - tile_row[y - 1]) % 2 == 1)


def check_gth_snes(directory):
    """snes-test.s through Snes9x: what check_snes checks of Mesen's dump, and the per-line files.
    Snes9x draws a line all at once at dot 128, and the V-IRQ handler's TM and COLDATA writes come
    before that on line 112, so they show from line 112 (row 111) on, a line before Mesen's dump
    has them (the harness's docs/dump.md, "Super Nintendo"; its tests/test_snes_core.py pins the
    same two values)."""
    meta = gth_info(directory, "SNES", "snes9x")
    expect("core options", meta.get("coreOptions"), ["snes9x_overscan=auto"])
    expect("rows, rowBytes", [meta.get(k) for k in ("rows", "rowBytes")], [["224"], ["90"]])
    # The NMI handler's VRAM and OAM writes come in forced blank, before the display starts
    for name, key in (("vram-writes.bin", "vramWrites"), ("oam-writes.bin", "oamWrites")):
        expect(name, gth_writes(directory, meta, name, key), [])
    # HDMA writes colour 0 before each of lines 10 to 224 (check_snes): row r (line r + 1) is drawn
    # with the writes for lines 10 to r + 1
    for r, counts in enumerate(gth_line_writes(directory, meta)):
        expect(f"line-writes.bin row {r}", counts, (min(max(r - 8, 0), 215), 0, 0, 0))
    check_snes(directory, last_line_before_irq=111)


CHECKS = {
    "snes": check_snes,
    "pce": check_pce,
    "gth-genesis": check_gth_genesis,
    "gth-pce": check_gth_pce,
    "gth-snes": check_gth_snes,
}


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in CHECKS:
        sys.exit(__doc__)
    try:
        CHECKS[sys.argv[1]](sys.argv[2])
    except (OSError, ValueError) as e:
        failures.append(str(e))
    for f in failures[:20]:
        print(f"{sys.argv[1]}: {f}", file=sys.stderr)
    if len(failures) > 20:
        print(f"{sys.argv[1]}: ... and {len(failures) - 20} more", file=sys.stderr)
    if failures:
        sys.exit(1)
    print(f"{sys.argv[1]}: dump OK")


if __name__ == "__main__":
    main()
