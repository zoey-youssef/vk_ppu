"""Tests check-scene.py on small made-up frames: python3 tools/dump/test/check-scene-test.py

Each test lists the rectangles the hardware would show, written out by hand, and the check must
find exactly the pixels where the memory disagrees."""

import importlib.util
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check-scene.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("check_scene", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

BLACK, RED, GREEN, BLUE = "black", "red", "green", "blue"
# Each console's brightest red, green and blue, as its core outputs them
GENESIS = {BLACK: (0, 0, 0), RED: (239, 0, 0), GREEN: (0, 239, 0), BLUE: (0, 0, 239)}
# Red and blue in shadow, and black and red highlighted
DARK_RED, DARK_BLUE, GREY, LIGHT_RED = "dark red", "dark blue", "grey", "light red"
GENESIS |= {DARK_RED: (115, 0, 0), DARK_BLUE: (0, 0, 115), GREY: (115, 117, 115), LIGHT_RED: (239, 117, 115)}
PCE = {BLACK: (0, 0, 0), RED: (255, 0, 0), GREEN: (0, 255, 0), BLUE: (0, 0, 255)}
MAGENTA = "magenta"
SNES = {**PCE, MAGENTA: (255, 0, 255)}


def png(width, height, rectangles, colours):
    """A black PNG with (x, y, width, height, colour) rectangles painted in order."""
    rows = [bytearray(width * 3) for _ in range(height)]
    for left, top, w, h, colour in rectangles:
        for y in range(top, top + h):
            rows[y][left * 3 : (left + w) * 3] = bytes(colours[colour]) * w

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\0" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class Frame(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dump = Path(directory.name)

    def differences(self, *rectangles):
        self.write(rectangles)
        return tool.differences(self.dump)

    def per_line(self, rows, writes, counts):
        """Makes the dump perLine=yes: `writes` maps a writes file to its (line, index, value) rows,
        and `counts(y)` gives row y's four counts of line-writes.bin."""
        for name, rows_of in writes.items():
            data = b"".join(struct.pack("<4H", line, 0, index, value) for line, index, value in rows_of)
            (self.dump / name).write_bytes(data)
        (self.dump / "line-writes.bin").write_bytes(
            b"".join(struct.pack("<4H", *counts(y)) for y in range(rows)))
        info = self.dump / "info.txt"
        info.write_text(info.read_text() + "perLine=yes\n")

    def run_script(self):
        command = [sys.executable, str(SCRIPT), str(self.dump)]
        return subprocess.run(command, capture_output=True, text=True)


class Genesis(Frame):
    """320 x 224, 32 x 32 cell planes: A at $C000, B at $E000, window $B000, sprites $A800,
    scroll $AC00. Tiles 1 to 3 are solid red, green and blue; tile 4 has only a red left column."""

    def setUp(self):
        super().setUp()
        self.vram = [0] * 0x8000
        for tile in (1, 2, 3):
            self.vram[tile * 16 : tile * 16 + 16] = [tile * 0x1111] * 16
        self.vram[4 * 16 : 5 * 16 : 2] = [0x1000] * 8
        self.cram = [0, 0x00E, 0x0E0, 0xE00] + [0] * 60
        self.vsram = [0] * 40
        self.reg = [0] * 24
        self.reg[1:6] = [0x44, 0x30, 0x2C, 0x07, 0x54]
        self.reg[0], self.reg[12], self.reg[13] = 0x04, 0x81, 0x2B

    def write(self, rectangles):
        for name, data in (("vram", self.vram), ("cram", self.cram), ("vsram", self.vsram)):
            (self.dump / f"{name}.bin").write_bytes(struct.pack(f">{len(data)}H", *data))
        (self.dump / "registers.bin").write_bytes(bytes(self.reg))
        (self.dump / "info.txt").write_text("console=Genesis\n")
        (self.dump / "screenshot.png").write_bytes(png(320, 224, rectangles, GENESIS))

    def cell(self, base, column, row, entry):
        self.vram[base // 2 + row * 32 + column] = entry

    def sprites(self, *sprites):
        """(x, y, size bits, tile map entry) each, linked in order."""
        for i, (x, y, size, entry) in enumerate(sprites):
            link = i + 1 if i + 1 < len(sprites) else 0
            at = 0xA800 // 2 + i * 4
            self.vram[at : at + 4] = [y + 128, size << 8 | link, entry, x + 128]

    def test_priorities(self):
        # Columns 2 and 34 are the same cell of a 32-cell plane
        for column, a, b in ((2, 1, 2), (4, 1, 0x8002), (6, 0x8001, 0x8002)):
            self.cell(0xC000, column, 1, a)
            self.cell(0xE000, column, 1, b)
        self.sprites((48, 8, 0, 3), (16, 8, 0, 3))
        self.assertEqual(
            self.differences(
                *((x + 256, 8, 8, 8, c) for x, c in ((16, RED), (32, GREEN), (48, RED))),
                (16, 8, 8, 8, BLUE), (32, 8, 8, 8, GREEN), (48, 8, 8, 8, RED),
            ),
            [],
        )

    def test_scroll(self):
        self.reg[16] = 1  # 64 x 32 cells, so row 1 is 64 cells in
        self.vram[0xC000 // 2 + 64 + 2] = 4
        self.vram[0xE000 // 2 + 64 + 4] = 0x804  # flipped: its right column
        self.vram[0xAC00 // 2 : 0xAC00 // 2 + 2] = [3, 0x3FF]
        self.vsram[:2] = [2, 0]
        self.assertEqual(self.differences((19, 6, 1, 8, RED), (38, 8, 1, 8, RED)), [])
        # Per line: line 10 of A by 5, the others not at all
        self.reg[11] = 3
        self.vram[0xAC00 // 2 : 0xAC00 // 2 + 2] = [0, 0]
        self.vram[0xAC00 // 2 + 20] = 5
        self.assertEqual(
            self.differences(
                (16, 6, 1, 8, RED), (16, 10, 1, 1, BLACK), (21, 10, 1, 1, RED),
                (39, 8, 1, 8, RED),
            ),
            [],
        )

        # Per row of cells: lines 8 to 15 by 5
        self.reg[11] = 2
        self.vram[0xAC00 // 2 + 16] = 5
        self.vram[0xAC00 // 2 + 20] = 0
        self.assertEqual(
            self.differences((16, 6, 1, 2, RED), (21, 8, 1, 6, RED), (39, 8, 1, 8, RED)), []
        )

    def test_vertical_scroll_per_column(self):
        self.reg[11] = 4
        self.cell(0xC000, 2, 1, 1)
        self.cell(0xC000, 4, 1, 1)
        self.cell(0xE000, 6, 1, 2)
        self.vsram[2:8] = [3, 0, 0, 0, 0, 5]  # A in cells 2-3, B in cells 6-7
        self.assertEqual(
            self.differences(
                (16, 5, 8, 8, RED), (32, 8, 8, 8, RED), (48, 3, 8, 8, GREEN),
                (272, 8, 8, 8, RED), (288, 8, 8, 8, RED), (304, 8, 8, 8, GREEN),
            ),
            [],
        )

    def test_vertical_flips(self):
        self.vram[6 * 16 : 6 * 16 + 2] = [0x1111] * 2  # a red top row
        self.cell(0xC000, 2, 1, 0x1006)
        self.sprites((100, 50, 1, 0x1006))  # two tiles high
        self.assertEqual(
            self.differences((16, 15, 8, 1, RED), (272, 15, 8, 1, RED), (100, 65, 8, 1, RED)), []
        )

    def test_window_replaces_plane_a(self):
        self.reg[17] = 0x80 | 19  # from x 304
        self.cell(0xC000, 6, 0, 1)  # also at x 304, under the window
        self.vram[0xB000 // 2 + 39] = 2  # 64 cells a row
        self.assertEqual(self.differences((48, 0, 8, 8, RED), (312, 0, 8, 8, GREEN)), [])

    def test_sprites(self):
        # 2 x 2 tiles go down the columns first; a flip mirrors the whole sprite
        self.vram[5 * 16 : 6 * 16] = self.vram[16:32]
        self.vram[7 * 16 : 8 * 16] = self.vram[48:64]
        self.sprites((100, 50, 0b0101, 0x804), (104, 54, 0, 2))
        # Tiles 4 to 7, flipped: 6 (empty) and 7 (blue) left, 4 (one column) and 5 (red) right
        self.assertEqual(
            self.differences(
                (104, 54, 8, 8, GREEN), (100, 58, 8, 8, BLUE), (108, 58, 8, 8, RED),
                (115, 50, 1, 8, RED),
            ),
            [],
        )

    def test_sprite_limits(self):
        self.sprites(*((i * 10, 20, 0, 1) for i in range(22)))
        self.assertEqual(self.differences(*((i * 10, 20, 8, 8, RED) for i in range(20))), [])
        # A line also stops after 320 sprite pixels, even off screen: ten 32-wide sprites
        self.sprites(*[(-20, 20, 0b1100, 5)] * 10, (30, 20, 0, 1))
        self.assertEqual(self.differences(), [])
        # A sprite at x 0 hides the later ones on its lines, after one at another x
        self.sprites((10, 20, 0, 1), (-128, 20, 0, 1), (30, 24, 0, 2))
        self.assertEqual(
            self.differences((10, 20, 8, 8, RED), (30, 28, 8, 4, GREEN)), []
        )

        self.sprites((-128, 20, 0, 1), (-128, 20, 0, 1), (30, 20, 0, 2))
        self.assertEqual(self.differences((30, 20, 8, 8, GREEN)), [])
        # or on the line after one that used up its 320 pixels, though hidden sprites did
        full = [(-20, 20, 0b1100, 5)] * 9
        self.sprites(*full, (-128, 20, 0b1100, 5), (-128, 28, 0, 1), (30, 28, 0, 2))
        self.assertEqual(self.differences((30, 29, 8, 7, GREEN)), [])

    def test_shadow_highlight(self):
        self.reg[12] |= 8
        self.vram[8 * 16 : 10 * 16] = [0xEEEE] * 16 + [0xFFFF] * 16
        self.cram[14] = 0x0E0
        self.cram[62:] = [0xEEE, 0xEEE]  # Never drawn
        brighten, darken = 0x6008, 0x6009  # Palette 3's colours 14 and 15
        # Each cell: planes A and B, a sprite over them (or None), and what shows with and without it
        low, high, empty = 1, 0x8001, 0x8000
        cells = (
            # Without priority the planes are in shadow. A transparent pixel's priority counts.
            (low, 0, None, DARK_RED, DARK_RED), (low, empty, None, RED, RED), (high, 0, None, RED, RED),
            (empty, low, None, RED, RED),
            (low, 0, brighten, RED, DARK_RED), (low, empty, brighten, LIGHT_RED, RED),
            (low, 0, darken, DARK_RED, DARK_RED), (low, empty, darken, DARK_RED, RED),
            (0, 0, brighten, BLACK, BLACK), (0, empty, brighten, GREY, BLACK),
            # A plane in front of the sprite hides its effect, which its own priority puts back
            (high, 0, darken, RED, RED), (high, 0, 0x8000 | darken, DARK_RED, RED),
            (high, 0, 0x8000 | brighten, LIGHT_RED, RED),
            # Sprites: as bright as the planes behind, but for those with priority and colour 14
            (low, 0, 3, DARK_BLUE, DARK_RED), (low, empty, 3, BLUE, RED), (low, 0, 0x8003, BLUE, DARK_RED),
            (low, 0, 8, GREEN, DARK_RED),
        )
        picture, sprites = [], []
        for i, (a, b, over, shows, without) in enumerate(cells):
            column, row = i % 8, 1 + i // 8 * 2
            self.cell(0xC000, column, row, a)
            self.cell(0xE000, column, row, b)
            picture += [(column * 8, row * 8, 8, 8, shows), (column * 8 + 256, row * 8, 8, 8, without)]
            if over is not None:
                sprites.append((column * 8, row * 8, 0, over))
        self.sprites(*sprites)
        self.assertEqual(self.differences(*picture), [])
        # Off, the same colours are drawn as they are
        self.reg[12] &= ~8
        self.sprites((100, 100, 0, 3))
        normal = {DARK_RED: RED}
        picture = [(x - 256, y, w, h, normal.get(c, c)) for x, y, w, h, c in picture[1::2]]
        picture += [(x + 256, y, w, h, c) for x, y, w, h, c in picture]
        self.assertEqual(self.differences(*picture, (100, 100, 8, 8, BLUE)), [])

    def test_undrawn_features(self):
        """Refused by name, though the picture matches."""
        self.assertEqual(self.differences(), [])
        for register, value, name in (
            (1, 0x04, "display off"), (0, 0x05, "display off"), (1, 0x40, "mode 4"),
            (1, 0xC4, "128 KB"), (0, 0x24, "left column"), (0, 0x00, "reduced colours"),
            (12, 0x83, "interlace"), (12, 0x85, "interlace"), (12, 0x01, "H40 bits"),
            (12, 0x80, "H40 bits"), (11, 1, "scroll mode 1"),
            (16, 0x02, "plane size"), (16, 0x20, "plane size"), (16, 0x13, "plane size"),
            (16, 0x31, "plane size"), (16, 0x33, "plane size"),
        ):
            with self.subTest(register=register, value=value):
                good, self.reg[register] = self.reg[register], value
                with self.assertRaisesRegex(ValueError, f"{name}.* doesn't draw"):
                    self.differences()
                self.reg[register] = good
        self.reg[12] |= 2
        self.write([])
        result = self.run_script()
        self.assertEqual(result.returncode, 2)
        self.assertIn("interlace", result.stderr)

    def test_changed_after_drawing(self):
        self.cell(0xE000, 2, 1, 1)
        picture = [(x, 8, 8, 8, RED) for x in (16, 272)]
        self.assertEqual(self.differences(*picture), [])
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, f"{self.dump}: 0 different pixels\n"))
        self.vram[16] = 0x1112  # one pixel of the tile, on screen twice
        self.assertEqual(self.differences(*picture), [(19, 8), (275, 8)])
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("2 different pixels", result.stdout)
        self.vram[16] = 0x1111
        for colour in (0x00C, 0x02E, 0x20E):  # a whole colour changed, in one channel
            self.cram[1] = colour
            self.assertEqual(len(self.differences(*picture)), 128)

    def test_per_line(self):
        """Colour 1 turns green from line 12, the backdrop blue from line 100, and the sprite goes
        off the screen from line 12: its list is read a line early, from field 3's VRAM."""
        self.cell(0xE000, 2, 1, 1)
        self.sprites((48, 8, 0, 3))
        picture = [(x, 8, 8, 4, RED) for x in (16, 272)] + [(x, 12, 8, 4, GREEN) for x in (16, 272)]
        picture += [(48, 8, 8, 4, BLUE), (0, 100, 320, 124, BLUE)]
        self.write(picture)
        rows = []
        for y in range(224):
            reg = list(self.reg)
            reg[7] = 3 if y >= 100 else 0
            rows.append(struct.pack("<32H", *reg, *[0] * 8))
        (self.dump / "line-registers.bin").write_bytes(b"".join(rows))
        writes = {"palette-writes.bin": [(11, 1, 0x0E0)], "vram-writes.bin": [(11, 0xA800 // 2, 0)],
                  "vsram-writes.bin": []}
        self.per_line(224, writes, lambda y: (y >= 12, y >= 11, 0, y >= 12))
        self.assertEqual(tool.differences(self.dump), [])
        self.assertEqual(self.run_script().returncode, 0)
        # Field 1's count for the sprite list draws no sprite on line 11
        self.per_line(224, writes, lambda y: (y >= 12, y >= 11, 0, y >= 11))
        self.assertEqual(tool.differences(self.dump), [(x, 11) for x in range(48, 56)])
        # Counts past the end of a writes file
        self.per_line(224, writes, lambda y: (y >= 12, 2 * (y >= 11), 0, y >= 12))
        self.assertEqual(self.run_script().returncode, 2)

    def test_unreadable(self):
        self.assertEqual(self.run_script().returncode, 2)
        self.write([])
        (self.dump / "vram.bin").write_bytes(b"")
        self.assertEqual(self.run_script().returncode, 2)
        self.write([])
        (self.dump / "info.txt").write_text("console=SNES\n")
        self.assertEqual(self.run_script().returncode, 2)


class PCEngine(Frame):
    """256 x 242, displayed from row 10 for 224 lines; background tiles 64 to 66 and sprite cells
    32 to 35 hold red, green and blue."""

    def setUp(self):
        super().setUp()
        self.vram = [100] * 1024 + [0] * 0x7C00  # the map, of an empty tile
        self.palette = [0] * 512
        self.sat = [0] * 256
        self.scroll = (0, 0)
        self.layers = 3  # FLAGS: background 1, sprites 2
        self.display_width, self.memory_width, self.vce = 0x041F, 0, 0
        # Colours 1, 2, 3 of palette 0 for each layer
        for base in (0, 256):
            self.palette[base + 1 : base + 4] = [0o070, 0o700, 0o007]
        for tile, value in ((64, 1), (65, 2), (66, 3)):
            self.vram[tile * 16 : tile * 16 + 8] = [
                (0xFF if value & 1 else 0) | (0xFF00 if value & 2 else 0)
            ] * 8
        for cell, value in ((32, 1), (33, 2), (34, 3)):
            for plane in (0, 1):
                if value >> plane & 1:
                    at = cell * 64 + plane * 16
                    self.vram[at : at + 16] = [0xFFFF] * 16

    def write(self, rectangles):
        rows = []
        for row in range(242):
            line = row - 10 if 10 <= row < 234 else None
            shown = line is not None
            x, y = self.scroll
            rows += [0] * 6 + [self.display_width] + [0] * 3 + [x, y + line if shown else y]
            rows += [self.layers | 8 * shown, line or 0, self.memory_width, self.vce]
        files = ("vram", self.vram), ("palette", self.palette), ("sat", self.sat), ("registers", rows)
        for name, data in files:
            (self.dump / f"{name}.bin").write_bytes(struct.pack(f"<{len(data)}H", *data))
        (self.dump / "info.txt").write_text("console=PC Engine\n")
        (self.dump / "screenshot.png").write_bytes(png(256, 242, rectangles, PCE))

    def sprites(self, *sprites):
        """(x, y, cell, attributes) each."""
        for i, (x, y, cell, attributes) in enumerate(sprites):
            self.sat[i * 4 : i * 4 + 4] = [y + 64, x + 32, cell * 2, attributes]

    def test_background_and_border(self):
        self.vram[0], self.vram[2] = 64, 65
        self.scroll = (3, 2)
        self.palette[256] = 0o007  # the border
        self.assertEqual(
            self.differences(
                (0, 0, 256, 10, BLUE), (0, 234, 256, 8, BLUE),
                (0, 10, 5, 6, RED), (253, 10, 3, 6, RED), (13, 10, 8, 6, GREEN),
            ),
            [],
        )

    def test_sprites(self):
        self.vram[4 * 32 + 4] = 64  # red at (32, 32)
        # Behind it, in front of it, and a flipped 32-wide one: cells 32 and 33 change places
        self.sprites((24, 32, 33, 0), (36, 36, 34, 0x80), (100, 50, 33, 0x900))
        self.assertEqual(
            self.differences(
                # The first sprite wins where they overlap, even where the background hides it
                (36, 46, 16, 16, BLUE), (24, 42, 16, 16, GREEN), (32, 42, 8, 8, RED),
                (100, 60, 16, 16, GREEN), (116, 60, 16, 16, RED),
            ),
            [],
        )

    def test_one_layer(self):
        self.palette[256] = 0o007
        self.vram[4 * 32 + 4] = 64
        self.sprites((100, 32, 33, 0))
        self.layers = 1
        border = (0, 0, 256, 10, BLUE), (0, 234, 256, 8, BLUE)
        self.assertEqual(self.differences(*border, (32, 42, 8, 8, RED)), [])
        self.layers = 2  # the border colour shows in place of the background
        self.assertEqual(self.differences((0, 0, 256, 242, BLUE), (100, 42, 16, 16, GREEN)), [])

    def test_undrawn_features(self):
        """Refused by name, though the picture matches."""
        self.assertEqual(self.differences(), [])
        for field, value, name in (
            ("layers", 0, "display off"), ("vce", 0x80, "grayscale"), ("vce", 1, "dot clock"),
            ("vce", 2, "dot clock"), ("memory_width", 3, "background tiles"),
            ("memory_width", 4, "four-colour sprites"), ("display_width", 0x0420, "width"),
        ):
            with self.subTest(field, value=value):
                good = getattr(self, field)
                setattr(self, field, value)
                with self.assertRaisesRegex(ValueError, f"{name}.* doesn't draw"):
                    self.differences()
                setattr(self, field, good)

    def test_vertical_flip(self):
        self.vram[36 * 64] = 0xFFFF  # a red top row
        self.sprites((24, 32, 36, 0x9000))  # 32 high: cell 36 is the top, so it ends up last
        self.assertEqual(self.differences((24, 73, 16, 1, RED)), [])

    def test_sprite_limit(self):
        # A 32-wide sprite counts as two of the 16
        self.sprites((200, 0, 32, 0x100), *((i * 12, 0, 34, 0) for i in range(15)))
        self.assertEqual(
            self.differences(
                *((i * 12, 10, 16, 16, BLUE) for i in range(14)),
                (200, 10, 16, 16, RED), (216, 10, 16, 16, GREEN),
            ),
            [],
        )

    def test_per_line(self):
        """The first column of tiles is red, colour 1. It turns blue from row 60, and map row 9
        (rows 82 to 89) green from row 70."""
        self.vram[0:1024:32] = [64] * 32
        picture = [(0, 10, 8, 50, RED), (0, 60, 8, 174, BLUE), (0, 82, 8, 8, GREEN)]
        self.write(picture)
        writes = {"palette-writes.bin": [(73, 1, 0o007)], "vram-writes.bin": [(83, 9 * 32, 65)]}
        self.per_line(242, writes, lambda y: (y >= 60, y >= 70, 0, 0))
        self.assertEqual(tool.differences(self.dump), [])
        self.assertEqual(self.run_script().returncode, 0)
        # Without the counts, the frame's start is drawn throughout
        (self.dump / "line-writes.bin").write_bytes(bytes(242 * 8))
        self.assertEqual(len(tool.differences(self.dump)), 8 * 174)

    def test_cd_console(self):
        """A PC Engine CD dump, with and without the per-line files, is drawn as a PC Engine one."""
        self.vram[0] = 64
        for per_line in (False, True):
            with self.subTest(per_line=per_line):
                self.write([(0, 10, 8, 8, RED)])
                if per_line:
                    writes = {"palette-writes.bin": [], "vram-writes.bin": []}
                    self.per_line(242, writes, lambda y: (0, 0, 0, 0))
                info = self.dump / "info.txt"
                info.write_text(info.read_text().replace("PC Engine", "PC Engine CD"))
                self.assertEqual(tool.differences(self.dump), [])

    def test_changed_after_drawing(self):
        self.sprites((24, 32, 32, 0))
        self.assertEqual(self.differences((24, 42, 16, 16, RED)), [])
        self.vram[32 * 64 + 5] = 0x7FFF
        self.assertEqual(self.differences((24, 42, 16, 16, RED)), [(24, 47)])


class Snes(Frame):
    """256 x 224 in mode 1: BG1's map at word $1000 and its 4-bit tiles at $2000, sprites' tiles at
    word 0. Colours 1 to 3 are red, green and blue, and sprite colour 2 (130) green. BG1 tile 1 is
    solid colour 1, and sprite tile 2 solid colour 2. Every sprite is below the picture."""

    def setUp(self):
        super().setUp()
        self.vram = [0] * 0x8000
        self.vram[0x2000 + 16 : 0x2000 + 24] = [0x00FF] * 8
        self.vram[2 * 16 : 2 * 16 + 8] = [0xFF00] * 8
        self.cgram = [0] * 256
        self.cgram[1:4] = [31, 31 << 5, 31 << 10]
        self.cgram[130] = 31 << 5
        self.oam = bytearray([0, 240, 0, 0] * 128 + [0] * 32)
        self.r = dict.fromkeys(tool.SNES_FIELDS, 0)
        self.r.update(INIDISP=0x0F, BGMODE=1, BG1SC=0x10, BG12NBA=0x02, TM=0x11)
        self.rows = lambda y: {}  # Each row's registers over self.r
        self.width = 256

    @staticmethod
    def colour(red, green, blue):
        """The name of a 5-bit colour, as Snes9x widens it to 8 bits a channel."""
        name = f"{red},{green},{blue}"
        SNES[name] = tuple(c << 3 | c >> 2 for c in (red, green, blue))
        return name

    def write(self, rectangles):
        files = (("vram", self.vram), ("cgram", self.cgram))
        for name, data in files:
            (self.dump / f"{name}.bin").write_bytes(struct.pack(f"<{len(data)}H", *data))
        (self.dump / "oam.bin").write_bytes(bytes(self.oam))
        rows = []
        for y in range(224):
            r = {**self.r, **self.rows(y)}
            rows.append(struct.pack("<45H", *(r[name] for name in tool.SNES_FIELDS)))
        (self.dump / "registers.bin").write_bytes(b"".join(rows))
        (self.dump / "info.txt").write_text("console=SNES\n")
        (self.dump / "screenshot.png").write_bytes(png(self.width, 224, rectangles, SNES))

    def test_background_and_sprite(self):
        # BG1 tile row 1 is drawn on lines 8 to 15: rows 7 to 14
        self.vram[0x1000 + 32 + 2] = 1
        self.oam[0:4] = [40, 20, 2, 0x30]
        self.assertEqual(self.differences((16, 7, 8, 8, RED), (40, 20, 8, 8, GREEN)), [])
        self.assertEqual(self.run_script().returncode, 0)
        # Scrolled by 3 to the left, and flipped vertically: the same solid tile
        self.r["BG1HOFS"] = 3
        self.vram[0x1000 + 32 + 2] = 0x8001
        self.assertEqual(self.differences((13, 7, 8, 8, RED), (40, 20, 8, 8, GREEN)), [])
        self.assertEqual(len(self.differences((16, 7, 8, 8, RED), (40, 20, 8, 8, GREEN))), 2 * 3 * 8)

    def test_colour_math_and_window(self):
        """BG1 plus the fixed colour (blue), but not in window 1 (x 20 to 255) for BG1 itself."""
        self.vram[0x1000 + 32 + 2 : 0x1000 + 32 + 4] = [1, 1]
        self.r.update(CGADSUB=0x01, COLDATA=31 << 10)
        self.assertEqual(self.differences((16, 7, 16, 8, MAGENTA)), [])
        self.r.update(W12SEL=0x02, WH0=20, WH1=255, TMW=0x01)
        self.assertEqual(self.differences((16, 7, 4, 8, MAGENTA)), [])

    def test_halved_subtraction(self):
        """Snes9x clears the subtracted colour's lowest red and blue bit before halving."""
        self.vram[0x1000 + 32 + 2] = 1
        self.cgram[1] = 30 | 30 << 5 | 30 << 10
        self.r.update(CGADSUB=0xC1, COLDATA=1 | 1 << 5 | 1 << 10)
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(15, 14, 15))), [])
        # Without halving, nothing is cleared
        self.r["CGADSUB"] = 0x81
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(29, 29, 29))), [])

    def test_halved_addition(self):
        """Snes9x's greens have a sixth bit, a copy of the top one: (2 * 16 + 1 + 2 * 17 + 1) / 4 is
        17, where 5 bits would give (16 + 17) / 2 = 16, as they do for red and blue."""
        self.vram[0x1000 + 32 + 2] = 1
        self.cgram[1] = 16 | 16 << 5 | 16 << 10
        self.r.update(CGADSUB=0x41, COLDATA=17 | 17 << 5 | 17 << 10)
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(16, 17, 16))), [])
        # Only where both have it
        self.r["COLDATA"] = 15 | 15 << 5 | 15 << 10
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(15, 15, 15))), [])

    def test_brightness(self):
        """Snes9x dims both colours to the brightness before the colour math, rounding each, and
        clips a sum at the dimmed white."""
        self.vram[0x1000 + 32 + 2] = 1
        self.r.update(INIDISP=0x07, CGADSUB=0x01, COLDATA=31 << 10)
        # Red 31 and blue 31 dim to 14 each (31 * 7 / 15 = 14.5, rounded to even)
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(14, 0, 14))), [])
        # White minus red 10, dimmed: 14 - 5; the PPU's order (21 dimmed) would give 10
        self.cgram[1] = 0x7FFF
        self.r.update(CGADSUB=0x81, COLDATA=10)
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(9, 14, 14))), [])
        # The sum clips at the dimmed white, 14, not 31
        self.r.update(CGADSUB=0x01, COLDATA=31)
        self.assertEqual(self.differences((16, 7, 8, 8, self.colour(14, 14, 14))), [])

    def test_priority_rotation(self):
        """With OAMADD's bit 15, the sprite drawn in front is OAMADD's (word address / 2)."""
        self.vram[3 * 16 : 3 * 16 + 8] = [0x00FF] * 8  # sprite tile 3: colour 1 (129)
        self.cgram[129] = 31
        self.oam[0:4] = [40, 20, 2, 0x30]
        self.oam[20:24] = [40, 20, 3, 0x30]  # sprite 5
        self.assertEqual(self.differences((40, 20, 8, 8, GREEN)), [])
        self.r["OAMADD"] = 0x8000 | 5 << 1
        self.assertEqual(self.differences((40, 20, 8, 8, RED)), [])
        self.r["OAMADD"] = 5 << 1  # without rotation, sprite 0 again
        self.assertEqual(self.differences((40, 20, 8, 8, GREEN)), [])

    def test_tile_limit_with_sprites_at_x_minus_256(self):
        """A sprite at X -256 shows nothing, but takes all its tiles from the line's 34. The
        rectangles are worked out from Snes9x's gfx.cpp, not from check-scene.py. SetupOBJ turns
        HPos -256 into 0, so OBJVisibleTiles is 8 for a sprite 64 wide, and leaves the line
        34 - 5 * 8 = -6 tiles here. DrawOBJS goes from the front sprite on, adding each one's 8
        before drawing up to that many of its tiles from the left: 2 of the first sprite's, then
        8 of each other one's."""
        for tile in range(256):  # every sprite tile solid colour 2
            self.vram[tile * 16 : tile * 16 + 8] = [0xFF00] * 8
        self.r["OBSEL"] = 2 << 5  # large sprites are 64 x 64
        shown, hidden = [(0, 0), (64, 0), (128, 0)], [(0, 1)] * 2  # X's low 8 bits, and bit 8
        for sprites, rectangles in (
            (shown + hidden, ((0, 20, 16, 64, GREEN), (64, 20, 128, 64, GREEN))),
            # In front, they're the ones that lose tiles
            (hidden + shown, ((0, 20, 192, 64, GREEN),)),
            # 4 sprites shown have 32 tiles, and the 5th leaves 2 for the first
            (shown + [(192, 0), (0, 1)], ((0, 20, 16, 64, GREEN), (64, 20, 192, 64, GREEN))),
            # Without them, 24 tiles are within the limit
            (shown, ((0, 20, 192, 64, GREEN),)),
        ):
            with self.subTest(sprites):
                self.oam = bytearray([0, 240, 0, 0] * 128 + [0] * 32)
                for i, (x, high) in enumerate(sprites):
                    self.oam[i * 4 : i * 4 + 4] = [x, 20, 0, 0x30]
                    self.oam[512 + i // 4] |= (high | 2) << i % 4 * 2
                self.assertEqual(self.differences(*rectangles), [])

    def test_sprite_palettes_without_colour_math(self):
        """Colour math applies only to sprite palettes 4 to 7."""
        self.cgram[128 + 4 * 16 + 2] = 31 << 5
        self.oam[0:4] = [40, 20, 2, 0x30]  # palette 0
        self.oam[4:8] = [60, 20, 2, 0x38]  # palette 4
        self.r.update(CGADSUB=0x10, COLDATA=31 << 10)
        self.assertEqual(
            self.differences((40, 20, 8, 8, GREEN), (60, 20, 8, 8, self.colour(0, 31, 31))), []
        )

    def test_mode_7(self):
        """The identity matrix: map entry (2, 1), tile 1 of colour 1, at x 16, line 8 (row 7)."""
        self.r.update(BGMODE=7, M7A=0x100, M7D=0x100, TM=0x01)
        self.vram[1 << 7 | 2] = 1
        for i in range(64):
            self.vram[64 + i] |= 1 << 8
        self.assertEqual(self.differences((16, 7, 8, 8, RED)), [])
        self.r["M7SEL"] = 0x01  # flipped horizontally
        self.assertEqual(self.differences((232, 7, 8, 8, RED)), [])
        # Vertically, row y shows the map's line 254 - y, less the 100 it's scrolled: 8 to 15 here
        self.r.update(M7SEL=0x02, M7VOFS=-100 & 0x1FFF)
        self.assertEqual(self.differences((16, 139, 8, 8, RED)), [])

    def mode_7_tile(self, column, tile, colour):
        """Map entry (column, 0) and its tile, of one colour. The matrix is the identity, so it's at
        x column * 8, lines 1 to 7 (rows 0 to 6)."""
        self.r.update(BGMODE=7, M7A=0x100, M7D=0x100, TM=0x01)
        self.vram[column] = self.vram[column] & 0xFF00 | tile
        for i in range(64):
            self.vram[tile * 64 + i] = self.vram[tile * 64 + i] & 0xFF | colour << 8

    def test_mode_7_outside_the_map(self):
        """Scrolled 16 columns left of the map: it wraps, or shows nothing, or tile 0."""
        self.vram = [0] * 0x8000
        self.mode_7_tile(126, 1, 1)  # x 1008 to 1015, 16 from the right edge
        self.mode_7_tile(0, 2, 2)
        self.r["M7HOFS"] = -16 & 0x1FFF
        for m7sel in (0x00, 0x40):
            self.r["M7SEL"] = m7sel
            self.assertEqual(self.differences((0, 0, 8, 7, RED), (16, 0, 8, 7, GREEN)), [])
        self.r["M7SEL"] = 0x80
        self.assertEqual(self.differences((16, 0, 8, 7, GREEN)), [])
        # Tile 0, which the map's other entries hold too, has colour 3 in its row 1 alone (line 1)
        for i in range(8):
            self.vram[8 + i] |= 3 << 8
        self.r["M7SEL"] = 0xC0
        rows = [(x, y, w, 1, BLUE) for y in range(0, 224, 8) for x, w in ((0, 16), (24, 232))]
        rows += [(16, y, 8, 1, BLUE) for y in range(8, 224, 8)]
        self.assertEqual(self.differences((16, 0, 8, 7, GREEN), *rows), [])

    def test_mode_7_flipped_whole_line(self):
        """The flip mirrors the whole line, whatever the windows hide or keep from colour math: x shows
        column 255 - x. The PPU does, and so does the harness's Snes9x from f0e2f0d on. Before that it
        mirrored each run of columns that the windows leave alike within itself."""
        self.vram = [0] * 0x8000
        self.mode_7_tile(2, 1, 1)  # columns 16 to 23, at x 232 to 239
        self.mode_7_tile(30, 2, 2)  # 240 to 247, at x 8 to 15
        self.r["M7SEL"] = 0x01
        flipped = [(232, 0, 8, 7, RED), (8, 0, 8, 7, GREEN)]
        self.assertEqual(self.differences(*flipped), [])
        # The background's window hides x 12 to 29
        self.r.update(W12SEL=0x02, WH0=12, WH1=29, TMW=0x01)
        self.assertEqual(self.differences((232, 0, 8, 7, RED), (8, 0, 4, 7, GREEN)), [])
        # The colour window prevents colour math there, which is off
        self.r.update(W12SEL=0, TMW=0, WOBJSEL=0x20, CGWSEL=0x20)
        self.assertEqual(self.differences(*flipped), [])

    def test_mode_7_flipped_with_mosaic(self):
        """A mosaic block shows column 255 less its first x, as the blocks start at the line's left."""
        self.vram = [0] * 0x8000
        self.mode_7_tile(2, 1, 1)  # columns 16 to 23
        self.mode_7_tile(30, 2, 2)  # 240 to 247
        # Blocks of 4: x 8 and 12 show columns 247 and 243, x 232 and 236 columns 23 and 19
        self.r.update(M7SEL=0x01, MOSAIC=0x31)
        self.assertEqual(self.differences((232, 0, 8, 8, RED), (8, 0, 8, 8, GREEN)), [])
        # Blocks of 5, which don't divide the line's 256: x 10 and 15 show columns 245 and 240, x 235
        # column 20. Each block's lines show its first one, so rows 0 to 4 show line 1, 5 to 9 line 6
        self.r["MOSAIC"] = 0x41
        self.assertEqual(self.differences((235, 0, 5, 10, RED), (10, 0, 10, 10, GREEN)), [])

    def test_large_tiles(self):
        """BG1's 16 x 16 tiles: map entry (1, 0) is tiles 2, 3, 18 and 19, lines 1 to 15. Tile 1 is
        cleared, as the other entries' (0) tiles 0, 1, 16 and 17 show."""
        self.vram[0x2000 + 16 : 0x2000 + 24] = [0] * 8
        for tile in (2, 3, 18, 19):
            self.vram[0x2000 + tile * 16 : 0x2000 + tile * 16 + 8] = [0x00FF] * 8
        self.vram[0x1000 + 1] = 2
        self.r["BGMODE"] = 0x11
        self.assertEqual(self.differences((16, 0, 16, 15, RED)), [])

    def test_forced_blank_rows_are_black(self):
        """Forced-blank rows are drawn black, whatever mode their registers hold."""
        self.vram[0x1000 + 32 + 2] = 1
        self.rows = lambda y: {"INIDISP": 0x8F, "BGMODE": 5} if y < 10 else {}
        self.assertEqual(self.differences((16, 10, 8, 5, RED)), [])

    def test_per_line(self):
        """Colour 1 turns green from row 10."""
        self.vram[0x1000 + 32 + 2] = 1
        self.write([(16, 7, 8, 3, RED), (16, 10, 8, 5, GREEN)])
        self.per_line(224, {"cgram-writes.bin": [(10, 1, 31 << 5)], "vram-writes.bin": [],
                            "oam-writes.bin": []}, lambda y: (y >= 10, 0, 0, 0))
        self.assertEqual(tool.differences(self.dump), [])
        (self.dump / "line-writes.bin").write_bytes(bytes(224 * 8))
        self.assertEqual(len(tool.differences(self.dump)), 8 * 5)

    def test_undrawn(self):
        for name, value, reason in (("BGMODE", 2, "background mode 2"), ("SETINI", 0x08, "pseudo-hires"),
                                    ("SETINI", 0x01, "interlace")):
            with self.subTest(reason):
                self.setUp()
                self.r[name] = value
                self.write([])
                result = self.run_script()
                self.assertEqual(result.returncode, 2)
                self.assertIn(reason, result.stderr)
        self.setUp()
        self.width = 512
        self.write([])
        self.assertIn("high resolution", self.run_script().stderr)


class CommittedScenes(unittest.TestCase):
    """Every committed scene's dump redraws its reference exactly, so a change to the readers that
    breaks a real frame fails here, not only on made-up ones."""

    def test_scenes_redraw(self):
        root = SCRIPT.parents[2]
        scenes = sorted(root.glob("*/*/assets/info.txt"))
        self.assertTrue(scenes)
        for info in scenes:
            assets, scene = info.parent, info.parent.parent.name
            with self.subTest(scene), tempfile.TemporaryDirectory() as directory:
                dump = Path(directory)
                for path in assets.iterdir():
                    if path.is_file():
                        (dump / path.name).symlink_to(path)
                (dump / "screenshot.png").symlink_to(root / "tests" / "reference" / f"{scene}.png")
                self.assertEqual(tool.differences(dump), [])


if __name__ == "__main__":
    unittest.main()
