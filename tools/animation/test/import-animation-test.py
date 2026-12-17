"""Tests import-animation.py on made-up dumps: python3 tools/animation/test/import-animation-test.py"""

import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tests"))
from png import write_png

spec = importlib.util.spec_from_file_location(
    "import_animation", ROOT / "tools" / "animation" / "import-animation.py"
)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
# A process can't import the script by its name, which has a hyphen
tool.ProcessPoolExecutor = ThreadPoolExecutor

FIRST = 100
WIDTH = 256  # Of every system's pictures
HEIGHT = 224
PCE_HEIGHT = 242
PLANE_B, SPRITES, SCROLLS = 0x2000, 0x3000, 0x3800
INFO = """formatVersion=1
console={console}
pin=0123456789abcdef0123456789abcdef01234567
recording=/Users/someone/inbox/game-1.gthrec
frame={frame}
width=256
height={height}
{more}perLine=no
"""


def tile(colour):
    """A Genesis tile of one colour."""
    return bytes([colour << 4 | colour]) * 32


def memory():
    """A frame: plane A shows tile 1 in its second row of cells, and tile 2 in its fourth."""
    vram = bytearray(65536)
    for column in range(32):
        struct.pack_into(">H", vram, (1 * 32 + column) * 2, 0x400 + 1)
        struct.pack_into(">H", vram, (3 * 32 + column) * 2, 0x400 + 2)
    vram[0x401 * 32 : 0x403 * 32] = tile(1) + tile(2)
    registers = bytearray(24)
    registers[0], registers[1] = 0x04, 0x44
    registers[4], registers[5], registers[13] = PLANE_B >> 13, SPRITES >> 9, SCROLLS >> 10
    cram = b"".join(struct.pack(">H", (i & 7) << 1 | (i >> 3) << 5) for i in range(64))
    return {"vram.bin": vram, "cram.bin": cram, "vsram.bin": bytearray(80), "registers.bin": registers}


def words(*values):
    return struct.pack(f"<{len(values)}H", *values)


def pce_tile(colour):
    """A PC Engine tile of one colour: its bit planes 0 and 1, then 2 and 3."""
    planes = [0xFF if colour >> n & 1 else 0 for n in range(4)]
    return bytes(planes[:2] * 8 + planes[2:] * 8)


def pce_memory(scroll_x=0, scroll_y=0):
    """A PC Engine frame: the display is 224 lines, from the picture's line 14. The background shows
    tile 0x100 in its second row and 0x101 in its fourth, over tile 0x110, which is empty. One sprite
    of a colour, at (40, 100)."""
    vram = bytearray(65536)
    for row in range(32):
        tile_number = {1: 0x100, 3: 0x101}.get(row, 0x110)
        vram[row * 64 : (row + 1) * 64] = words(*[tile_number] * 32)
    vram[0x100 * 32 : 0x102 * 32] = pce_tile(1) + pce_tile(2)
    vram[0x80 * 128 : 0x80 * 128 + 32] = words(*[0xFFFF] * 16)
    sat = bytearray(512)
    sat[:8] = words(100 + 64, 40 + 32, 0x80 << 1, 0x80)
    rows = []
    for row in range(PCE_HEIGHT):
        displayed = 14 <= row < 238
        line = row - 14 if displayed else 0
        drawn_y = (scroll_y + line) & 0x1FF if displayed else scroll_y
        fields = [0xC8, 0, scroll_x, scroll_y, 0, 0, 31, 0, 0, 0]
        rows.append(words(*fields, scroll_x, drawn_y, 3 | displayed << 3, line, 0, 0))
    palette = bytearray(words(*range(512)))
    return {"vram.bin": vram, "palette.bin": palette, "sat.bin": sat, "registers.bin": b"".join(rows)}


def copy(files):
    return {name: bytearray(data) for name, data in files.items()}


def unpack(out, index, total=2056, size=32):
    """(changing blocks by number, its row of frames.bin) of a frame, from the files written. `total`
    is how many blocks the system has, and `size` the bytes of a row."""
    blocks = (out / "blocks.bin").read_bytes()
    assert len(blocks) == 8 + 2 * total
    frames, count = struct.unpack_from("<2I", blocks)
    numbers = struct.unpack_from(f"<{count}H", blocks, 8)
    contents = (out / "contents.bin").read_bytes()
    picks = struct.unpack(f"<{frames * count}H", (out / "picks.bin").read_bytes())
    row = picks[index * count : (index + 1) * count]
    frame = (out / "frames.bin").read_bytes()[index * size : (index + 1) * size]
    return {n: contents[p * 32 : p * 32 + 32] for n, p in zip(numbers, row)}, frame


class Case(unittest.TestCase):
    """A scene and its dumps, which a test writes and imports."""

    console, directory, height, more = "Genesis", "genesis", HEIGHT, ""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root, self.dumps = Path(directory.name) / "repo", Path(directory.name) / "dumps"
        self.assets = self.root / self.directory / "game_boss" / "assets"
        self.out = self.assets / "animation"

    def draw(self, files):
        system = tool.SYSTEMS[self.console]
        return system.draw({name: bytes(data) for name, data in files.items()}, WIDTH, self.height)

    def info(self, frame):
        return INFO.format(frame=frame, console=self.console, height=self.height, more=self.more)

    def write(self, frames, pictures=None):
        """Writes the dumps of `frames`, with the pictures of other memory where `pictures` (by
        index) says what they were drawn with, and the scene from the first."""
        for i, files in enumerate(frames):
            dump = self.dumps / str(FIRST + i)
            dump.mkdir(parents=True, exist_ok=True)
            for name, data in files.items():
                (dump / name).write_bytes(data)
            (dump / "info.txt").write_text(self.info(FIRST + i))
            rows = (pictures or {}).get(i) or self.draw(files)
            write_png(dump / "screenshot.png", WIDTH, self.height, rows)
        self.assets.mkdir(parents=True, exist_ok=True)
        for name, data in frames[0].items():
            (self.assets / name).write_bytes(data)
        info = self.info(FIRST).replace("/Users/someone/inbox/", "")
        (self.assets / "info.txt").write_text(info)

    def imports(self):
        return tool.import_animation("game_boss", self.dumps, self.root)

    def refuses(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            self.imports()
        self.assertFalse(self.out.exists(), "a refusal wrote something")


class ImportGenesis(Case):
    def test_holds_what_changes(self):
        first, second, third = memory(), memory(), memory()
        second["vram.bin"][0x401 * 32 : 0x402 * 32] = tile(5)
        second["registers.bin"][7] = 3
        second["cram.bin"] = second["cram.bin"][:34] + b"\x0e\x0e" + second["cram.bin"][36:]
        third["vsram.bin"][0:4] = b"\x00\x02\x01\x03"
        third["vsram.bin"][78:80] = b"\x00\x09"  # The last column's
        self.write([first, second, third])
        _, size, count, differing = self.imports()
        self.assertEqual((count, differing), (3, []))
        for i, files in enumerate((first, second, third)):
            blocks, frame = unpack(self.out, i)
            # Only the blocks that change are stored, in every frame: the tile, a palette, and the
            # first and last columns' scrolls, whose block VSRAM only half fills
            expected = {
                0x401: files["vram.bin"][0x401 * 32 : 0x402 * 32],
                2048 + 1: files["cram.bin"][32:64],
                2052: files["vsram.bin"][:32],
                2054: files["vsram.bin"][64:] + bytes(16),
            }
            self.assertEqual(blocks, {at: bytes(data) for at, data in expected.items()})
            self.assertEqual(frame, files["registers.bin"] + bytes(8))  # No writes
        # Seven contents: two each, but the scrolls' two blocks start the same (empty)
        self.assertEqual((self.out / "contents.bin").stat().st_size, 7 * 32)
        # A file can't be empty, so it has a write that is no frame's
        self.assertEqual((self.out / "changes.bin").read_bytes(), bytes(6))
        self.assertEqual(size, sum(path.stat().st_size for path in self.out.glob("*.bin")))
        self.assertEqual(
            (self.out / "info.txt").read_text(),
            "recording=game-1.gthrec\nframes=100-102\ndifferentPixels=\n",
        )

    def test_undoes_a_late_tile(self):
        """Tiles 1 and 2 are written, but tile 2 only after the picture had passed it."""
        first, second = memory(), memory()
        second["vram.bin"][0x401 * 32 : 0x403 * 32] = tile(5) + tile(6)
        drawn = copy(second)
        drawn["vram.bin"][0x402 * 32 : 0x403 * 32] = tile(2)
        self.write([first, second, second], {1: self.draw(drawn)})
        self.assertEqual(self.imports()[3], [])
        self.assertEqual(unpack(self.out, 1)[0], {0x401: tile(5), 0x402: tile(2)})
        self.assertEqual(unpack(self.out, 2)[0], {0x401: tile(5), 0x402: tile(6)})

    def test_undoes_part_of_a_tile(self):
        """The write lands when three of the tile's rows have been drawn."""
        first, second = memory(), memory()
        second["vram.bin"][0x401 * 32 : 0x402 * 32] = tile(5)
        drawn = copy(second)
        drawn["vram.bin"][0x401 * 32 : 0x401 * 32 + 12] = tile(1)[:12]
        self.write([first, second], {1: self.draw(drawn)})
        self.assertEqual(self.imports()[3], [])
        self.assertEqual(unpack(self.out, 1)[0], {0x401: tile(1)[:12] + tile(5)[12:]})

    def test_undoes_a_late_register(self):
        first, second = memory(), memory()
        second["registers.bin"][7] = 3
        second["registers.bin"][20] = 9  # A DMA register, which no picture shows
        self.write([first, second], {1: self.draw(first)})
        self.assertEqual(self.imports()[3], [])
        registers = unpack(self.out, 1)[1]
        self.assertEqual((registers[7], registers[20]), (0, 9))

    def test_counts_what_still_differs(self):
        """The backdrop changes at line 200, which one set of registers can't show."""
        first, second = memory(), memory()
        second["registers.bin"][7] = 3
        self.write([first, second], {1: self.draw(first)[:200] + self.draw(second)[200:]})
        self.assertEqual(self.imports()[3], [f"2:{24 * WIDTH}"])
        self.assertIn(f"differentPixels=2:{24 * WIDTH}\n", (self.out / "info.txt").read_text())

    def test_refuses_other_dumps(self):
        self.write([memory(), memory(), memory()])
        path = self.dumps / str(FIRST + 1) / "info.txt"
        good = path.read_text()
        for old, new, reason in (
            ("formatVersion=1", "formatVersion=3", "formatVersion isn't 1 or 2"),
            ("width=256", "width=256\nwarning=something", "has warnings"),
            (f"console={self.console}", "console=PC Engine", f"not a {self.console} dump"),
            ("frame=101", "frame=107", f"not a {self.console} dump of frame 101"),
            ("game-1", "game-2", "not from the scene's recording"),
            ("pin=0", "pin=1", "its pin isn't the scene's"),
        ):
            with self.subTest(new):
                self.assertIn(old, good)
                path.write_text(good.replace(old, new))
                self.refuses(reason)
        path.write_text(good)
        (self.assets / "cram.bin").write_bytes(bytes(128))
        self.refuses("isn't the scene's dump")

    def per_line(self, frames, **memories):
        """Writes the frames as perLine=yes dumps. `memories` are lists of the (line, word, value) written
        while the second frame's picture was drawn: palette, vram or vsram. Each shows from its line on,
        or nowhere if that's past the picture."""
        dumps = []
        for i, files in enumerate(frames):
            written = {name: (memories.get(name, []) if i == 1 else []) for name in ("palette", "vram", "vsram")}
            counts = [[sum(line <= y for line, _, _ in writes) for writes in written.values()] for y in range(HEIGHT)]
            row = bytes(b for value in files["registers.bin"] for b in (value, 0)) + bytes(16)
            per_line = {f"{name}-writes.bin": b"".join(words(line, 0, word, value) for line, word, value in writes)
                        for name, writes in written.items()}
            per_line["line-writes.bin"] = b"".join(words(*count, count[1]) for count in counts)
            per_line["line-registers.bin"] = row * HEIGHT
            dumps.append({**files, **per_line})
        self.write(dumps)
        for i in range(len(frames)):
            path = self.dumps / str(FIRST + i) / "info.txt"
            sizes = "".join(f"{name}Writes={len(dumps[i][f'{name}-writes.bin']) // 8}\n"
                            for name in ("palette", "vram", "vsram"))
            info = path.read_text().replace("perLine=no\n", f"rows=224\nrowBytes=64\n{sizes}perLine=yes\n")
            path.write_text(info)
        return dumps

    def test_holds_vram_writes_by_line(self):
        """Tile 2, in the fourth row of cells, changes while its rows are drawn. Its last row changes
        again after the picture, which is the next frame's."""
        first, second, third = memory(), memory(), memory()
        last = 0x402 * 16 + 15
        third["vram.bin"][last * 2 : last * 2 + 2] = b"\x66\x66"
        writes = [(26, 0x402 * 16 + n, 0x5555) for n in range(8, 16)] + [(27, last, 0x3333)]
        self.per_line([first, second, third], vram=[*writes, (HEIGHT, last, 0x6666)])
        self.assertEqual(self.imports()[2:], (3, []))
        changes = (self.out / "changes.bin").read_bytes()
        self.assertEqual(changes, b"".join(words(*write) for write in writes))
        ranges = [struct.unpack("<2I", unpack(self.out, i)[1][24:]) for i in range(3)]
        self.assertEqual(ranges, [(0, 0), (0, 9), (9, 9)])
        # The memory is the picture's start, with nothing written yet
        self.assertEqual([unpack(self.out, i)[0][0x402][-2:] for i in range(3)], [b"\x22\x22"] * 2 + [b"\x66\x66"])

    def test_a_per_line_dump_is_never_mended(self):
        """Its picture doesn't follow from its memory, and though the frame before's would fit, it says
        what was drawn: the difference is reported."""
        first, second = memory(), memory()
        second["vram.bin"][0x401 * 32 : 0x402 * 32] = tile(5)
        self.per_line([first, second])
        write_png(self.dumps / str(FIRST + 1) / "screenshot.png", WIDTH, HEIGHT, self.draw(first))
        self.assertEqual(self.imports()[3], [f"2:{8 * WIDTH}"])
        self.assertEqual(unpack(self.out, 1)[0], {0x401: tile(5)})

    def test_refuses_what_it_cannot_hold(self):
        sprite = SPRITES // 2 + 255  # The last word of the sprite table in H32
        many = [(100, 0x401 * 16 + n % 16, n) for n in range(257)]
        for memories, reason in (
            ({"palette": [(100, 1, 0x00E)]}, "wrote colours or vertical scrolls while the picture was drawn"),
            ({"vsram": [(100, 1, 3)]}, "wrote colours or vertical scrolls while the picture was drawn"),
            ({"vram": [(100, sprite, 3)]}, "frame 2 of the animation: the game wrote the sprite table"),
            ({"vram": many}, "wrote 257 words of VRAM while the picture was drawn, .* holds 256"),
        ):
            with self.subTest(reason=reason, memories=list(memories)):
                self.per_line([memory(), memory()], **memories)
                self.refuses(reason)
        # One word after the table, and as many writes as there's room for
        self.per_line([memory(), memory()], vram=[(100, sprite + 1, 3), *many[:255]])
        self.assertEqual(self.imports()[2:], (2, []))

    def test_refuses_the_whole_sprite_table_in_h40(self):
        """H40's table has 80 sprites, where H32's has 64, and starts at a multiple of 1024 bytes."""
        files = memory()
        files["registers.bin"][12] = 0x81
        files["registers.bin"][5] |= 1  # Which H40 ignores
        files["line-writes.bin"] = words(0, 1, 0, 1) * HEIGHT
        table = SPRITES // 2
        for word, refused in ((table - 1, False), (table, True), (table + 319, True), (table + 320, False)):
            with self.subTest(word=word - table):
                files["vram-writes.bin"] = words(0, 0, word, 3)
                if refused:
                    with self.assertRaisesRegex(ValueError, "wrote the sprite table"):
                        tool.Genesis.vram_writes(files)
                else:
                    self.assertEqual(tool.Genesis.vram_writes(files), [(0, word, 3)])

    def test_refuses_wrong_counts_of_vram_writes(self):
        self.per_line([memory(), memory()], vram=[(1, 0x401 * 16, 3)])
        path = self.dumps / str(FIRST + 1) / "line-writes.bin"
        path.write_bytes(words(0, 0, 0, 0) + words(0, 1, 0, 1) + bytes(222 * 8))
        self.refuses("frame 2 of the animation: line-writes.bin's count of VRAM writes on line 2 is wrong")
        # More than there are
        path.write_bytes(words(0, 2, 0, 2) * HEIGHT)
        self.refuses("counts more writes than vram-writes.bin has")
        files = {**memory(), "vram-writes.bin": words(0, 0, 1, 3), "line-writes.bin": words(0, 2, 0, 2) * HEIGHT}
        with self.assertRaisesRegex(ValueError, "count of VRAM writes on line 0 is wrong"):
            tool.Genesis.vram_writes(files)

    def test_refuses_registers_that_change_down_the_picture(self):
        dumps = self.per_line([memory(), memory()])
        rows = bytearray(dumps[1]["line-registers.bin"])
        rows[100 * 64 + 7 * 2] = 3
        (self.dumps / str(FIRST + 1) / "line-registers.bin").write_bytes(rows)
        self.refuses("the registers change while the picture is drawn")
        # Register 1's bit next to the one that turns DMA on
        rows[100 * 64 + 7 * 2], rows[100 * 64 + 1 * 2] = 0, 0x44 ^ 0x20
        (self.dumps / str(FIRST + 1) / "line-registers.bin").write_bytes(rows)
        self.refuses("the registers change while the picture is drawn")

    def test_takes_dma_while_the_picture_is_drawn(self):
        """Only the registers that run it change: DMA on, its length and its source."""
        dumps = self.per_line([memory(), memory()])
        rows = bytearray(dumps[1]["line-registers.bin"])
        rows[100 * 64 + 1 * 2] |= 0x10
        rows[100 * 64 + 19 * 2 : 100 * 64 + 24 * 2] = words(1, 2, 3, 4, 5)
        (self.dumps / str(FIRST + 1) / "line-registers.bin").write_bytes(rows)
        self.assertEqual(self.imports()[2:], (2, []))

    def test_reads_the_version_that_scenes_do(self):
        self.write([memory(), memory()])
        with unittest.mock.patch.object(tool.import_scene, "FORMAT_VERSIONS", ("2",)):
            self.refuses("formatVersion isn't 2")

    def test_command_line_refuses_a_bad_info(self):
        """import-scene.py's own refusal, reported without a traceback."""
        self.write([memory(), memory()])
        (self.dumps / str(FIRST + 1) / "info.txt").write_text("not a key and a value\n")
        script = ROOT / "tools" / "animation" / "import-animation.py"
        ran = subprocess.run(
            [sys.executable, script, "game_boss", self.dumps], cwd=self.root, capture_output=True, text=True
        )
        self.assertEqual(ran.returncode, 1)
        self.assertRegex(ran.stderr, r"^import-animation\.py: info\.txt has a line that isn't key=value")
        self.assertFalse(self.out.exists())

    def test_refuses_a_gap(self):
        self.write([memory(), memory(), memory()])
        (self.dumps / str(FIRST + 1)).rename(self.dumps / "aside")
        self.refuses("without a gap")

    def test_refuses_to_overwrite(self):
        self.write([memory(), memory()])
        self.imports()
        before = {path: path.read_bytes() for path in self.out.iterdir()}
        with self.assertRaisesRegex(ValueError, "exists"):
            self.imports()
        self.assertEqual({path: path.read_bytes() for path in self.out.iterdir()}, before)


class ImportSegaCd(ImportGenesis):
    """A Sega CD scene, whose dumps are a Genesis one's and two files that nothing here reads."""

    console, directory = "Sega CD", "segacd"

    def write(self, frames, pictures=None):
        super().write(frames, pictures)
        for i in range(len(frames)):
            (self.dumps / str(FIRST + i) / "wordram.bin").write_bytes(bytes(262144))
            (self.dumps / str(FIRST + i) / "asic.bin").write_bytes(bytes(56))


class ImportPcEngine(Case):
    console, directory, height = "PC Engine", "pce", PCE_HEIGHT
    more = "rows=242\nrowBytes=32\n"

    def unpack(self, index):
        """The frame's changing blocks, and its strips."""
        blocks, frame = unpack(self.out, index, 2048 + 32 + 16, 8)
        first, end = struct.unpack("<2I", frame)
        return blocks, list(struct.iter_unpack("<7H", (self.out / "strips.bin").read_bytes()))[first:end]

    @staticmethod
    def strips(scroll_x, scroll_y):
        """pce_memory()'s strips: the border above the display, the display, and the border below."""
        return [(line, scroll_x, scroll_y, flags, 0, 0, 31) for line, flags in ((0, 3), (14, 11), (238, 3))]

    @staticmethod
    def set_row(files, line, **fields):
        """Changes a line's registers, by the number of the field in its row."""
        rows = files["registers.bin"] = bytearray(files["registers.bin"])
        for field, value in fields.items():
            struct.pack_into("<H", rows, line * 32 + int(field[1:]) * 2, value)

    def per_line(self, frames, writes=(), counts=lambda line: 0, name="vram-writes.bin"):
        """Writes perLine=yes dumps of `frames`, as the harness does, and the scene. The second has
        these (word, value) `writes`, of which counts(line) are in the memory when a line is drawn."""
        dumps = []
        for i, files in enumerate(frames):
            log = b"".join(words(120, 0, *write) for write in writes) if i == 1 else b""
            row = [(counts(line), 0) if name.startswith("palette") else (0, counts(line))
                   for line in range(PCE_HEIGHT)]
            lines = b"".join(words(*n, 0, 0) for n in row) if i == 1 else bytes(PCE_HEIGHT * 8)
            dumps.append({**files, "palette-writes.bin": b"", "vram-writes.bin": b"",
                          "line-writes.bin": lines, name: log})
        self.write(dumps)
        for i, files in enumerate(dumps):
            made = [len(files[log]) // 8 for log in ("palette-writes.bin", "vram-writes.bin")]
            path = self.dumps / str(FIRST + i) / "info.txt"
            info = path.read_text().replace("formatVersion=1", "formatVersion=2")
            more = "paletteWrites={}\nvramWrites={}\nperLine=yes\n".format(*made)
            path.write_text(info.replace("perLine=no\n", more))

    def test_holds_what_changes(self):
        """A tile, a colour and the sprite, which are blocks of VRAM, the palette and the SAT, and the
        scroll, past the end of the lines' 9 bits."""
        first, second, third = pce_memory(), pce_memory(7, 500), pce_memory()
        second["vram.bin"][0x100 * 32 : 0x101 * 32] = pce_tile(5)
        second["palette.bin"][258 * 2 : 259 * 2] = words(0x1C0)
        third["sat.bin"][:2] = words(101 + 64)
        self.write([first, second, third])
        self.assertEqual(self.imports()[2:], (3, []))
        for i, files in enumerate((first, second, third)):
            blocks, frame = self.unpack(i)
            expected = {
                0x100: files["vram.bin"][0x100 * 32 : 0x101 * 32],
                2048 + 16: files["palette.bin"][256 * 2 : 272 * 2],
                2080: files["sat.bin"][:32],
            }
            self.assertEqual(blocks, {at: bytes(data) for at, data in expected.items()})
            self.assertEqual(frame, self.strips(7, 500) if i == 1 else self.strips(0, 0))
        # The first and third frames share their strips
        self.assertEqual((self.out / "strips.bin").stat().st_size, 6 * 14)

    def test_undoes_a_late_tile(self):
        """Both tiles are written, but when tile 0x100's first three rows were already drawn."""
        first, second = pce_memory(), pce_memory()
        second["vram.bin"][0x100 * 32 : 0x102 * 32] = pce_tile(2) + pce_tile(1)
        drawn = copy(second)
        drawn["vram.bin"][0x100 * 32 : 0x100 * 32 + 6] = pce_tile(1)[:6]
        self.write([first, second], {1: self.draw(drawn)})
        self.assertEqual(self.imports()[3], [])
        self.assertEqual(
            self.unpack(1)[0], {0x100: pce_tile(1)[:6] + pce_tile(2)[6:], 0x101: pce_tile(1)}
        )

    def test_counts_what_still_differs(self):
        """A colour changes at the picture's line 110, under the sprite, which VRAM can't show."""
        first, second = pce_memory(), pce_memory()
        second["palette.bin"][259 * 2 : 260 * 2] = words(0x1C0)
        second["palette.bin"][257 * 2 : 258 * 2] = words(0x1C0)
        self.write([first, second], {1: self.draw(first)[:120] + self.draw(second)[120:]})
        self.assertEqual(self.imports()[3], [f"2:{6 * 16}"])

    def test_holds_registers_by_line(self):
        """Lines 100 to 119 scroll on their own, and lines 150 on are without sprites and with a wider
        tile map. The registers as written, which aren't what lines are drawn from, aren't held."""
        first, second = pce_memory(), pce_memory()
        for line in range(100, 120):
            self.set_row(second, line, _0=0xCC, _1=200, _2=33, _3=300, _10=33, _11=300 + line - 100)
        for line in range(150, 238):
            self.set_row(second, line, _12=9, _14=0x10)
        second["sat.bin"][:2] = words(101 + 64)
        self.write([first, second])
        self.assertEqual(self.imports()[2:], (2, []))
        border, display, below = self.strips(0, 0)
        self.assertEqual(self.unpack(1)[1], [
            border, display, (100, 33, 300, 11, 86, 0, 31), (120, 0, 106, 11, 106, 0, 31),
            (150, 0, 136, 9, 136, 0x10, 31), below,
        ])

    def test_takes_writes_that_never_show(self):
        """The second frame writes a tile that nothing shows, down the picture: the animation holds the
        memory as the picture started."""
        first, second = pce_memory(), pce_memory(7, 500)
        self.per_line([first, second], [(0x200 * 16, 0xFFFF), (0x200 * 16 + 1, 0xFFFF)],
                      lambda line: min(max(line - 120, 0), 2))
        second["sat.bin"][:2] = words(101 + 64)
        (self.dumps / str(FIRST + 1) / "sat.bin").write_bytes(second["sat.bin"])
        write_png(self.dumps / str(FIRST + 1) / "screenshot.png", WIDTH, PCE_HEIGHT, self.draw(second))
        self.assertEqual(self.imports()[2:], (2, []))
        self.assertEqual(self.unpack(1), ({2080: bytes(second["sat.bin"][:32])}, self.strips(7, 500)))

    def test_refuses_writes_that_show(self):
        """A row of tile 0x101, on lines 38 to 45, and the background's colour, each from line 40 on."""
        for name, write in (("vram-writes.bin", (0x101 * 16 + 5, 0xFFFF)), ("palette-writes.bin", (0, 0x1C0))):
            with self.subTest(name):
                self.per_line([pce_memory(), pce_memory()], [write], lambda line: int(line >= 40), name)
                self.refuses("101: the game wrote memory while the picture was drawn, and it shows")

    def test_refuses_the_colour_encoders_register(self):
        second = pce_memory()
        self.set_row(second, 100, _15=4)
        self.write([pce_memory(), second])
        self.refuses("the VCE's control register changes")

    def test_refuses_a_missing_row(self):
        second = pce_memory()
        self.write([pce_memory(), second])
        (self.dumps / str(FIRST + 1) / "registers.bin").write_bytes(second["registers.bin"][32:])
        self.refuses("registers.bin isn't 7744 bytes")


class ImportPcEngineCd(ImportPcEngine):
    """A PC Engine CD scene, whose dumps differ in the console alone, so it takes the same ones."""

    console, directory = "PC Engine CD", "pcecd"

    def test_refuses_the_other_console(self):
        """A PC Engine dump among a PC Engine CD scene's."""
        self.write([pce_memory(), pce_memory()])
        info = self.dumps / str(FIRST + 1) / "info.txt"
        info.write_text(info.read_text().replace("PC Engine CD", "PC Engine"))
        self.refuses("not a PC Engine CD dump of frame 101")


SNES_HEIGHT = 224
SNES_FIELDS = tool.check_scene.SNES_FIELDS


def snes_tile(colour):
    """A SNES tile of one colour: its bit planes 0 and 1, then 2 and 3."""
    planes = [0xFF if colour >> n & 1 else 0 for n in range(4)]
    return bytes(planes[:2] * 8 + planes[2:] * 8)


def snes_memory(writes=(), counts=lambda line: 0, **fields):
    """A SNES frame in mode 1. BG1 shows tile 0x101 in its second row and 0x102 in its fourth, over
    tile 0x100, which is empty, and the first sprite is tile 0x103, at (40, 100). `writes` are the
    (colour, value) written while it's drawn, the first counts(line) of them before the line, and
    `fields` are registers, as values or functions of the line."""
    vram = bytearray(65536)
    for row in range(32):
        number = {1: 0x101, 3: 0x102}.get(row, 0x100)
        vram[row * 64 : (row + 1) * 64] = words(*[number] * 32)
    vram[0x101 * 32 : 0x104 * 32] = snes_tile(1) + snes_tile(2) + snes_tile(3)
    oam = bytearray(bytes([0, 240, 0, 0]) * 128 + bytes(32))
    oam[:4] = bytes([40, 100, 3, 0x31])
    values = {"INIDISP": 15, "BGMODE": 1, "TM": 0x11, **fields}
    fields = [values.get(name, 0) for name in SNES_FIELDS]
    rows = [
        words(*(value(line) if callable(value) else value for value in fields))
        for line in range(SNES_HEIGHT)
    ]
    return {
        "vram.bin": vram,
        "cgram.bin": bytearray(words(*(i * 37 for i in range(256)))),
        "oam.bin": oam,
        "registers.bin": b"".join(rows),
        "cgram-writes.bin": b"".join(words(9, 280, *write) for write in writes),
        "vram-writes.bin": b"",
        "oam-writes.bin": b"",
        "line-writes.bin": b"".join(words(counts(line), 0, 0, 0) for line in range(SNES_HEIGHT)),
    }


class ImportSnes(Case):
    console, directory, height = "SNES", "snes", SNES_HEIGHT

    def info(self, frame):
        """With the counts of the writes that the dump's files have."""
        more = "rows=224\nrowBytes=90\n"
        for key, name in (("paletteWrites", "cgram"), ("vramWrites", "vram"), ("oamWrites", "oam")):
            more += f"{key}={(self.dumps / str(frame) / f'{name}-writes.bin').stat().st_size // 8}\n"
        text = INFO.format(frame=frame, console=self.console, height=self.height, more=more)
        return text.replace("perLine=no", "perLine=yes")

    def changes(self, index):
        """A frame's two lists of (line, register's name or colour, value)."""
        ranges = struct.unpack_from("<4I", (self.out / "frames.bin").read_bytes(), index * 16)
        changes = list(struct.iter_unpack("<3H", (self.out / "changes.bin").read_bytes()))
        registers, colours = changes[ranges[0] : ranges[1]], changes[ranges[2] : ranges[3]]
        return [(line, SNES_FIELDS[field], value) for line, field, value in registers], colours

    def test_holds_what_changes(self):
        """A tile, a colour and OAM's two tables, which are blocks of VRAM, CGRAM and OAM, and
        registers: one for the whole frame, and one that has a split in one frame only."""
        first = snes_memory()
        second = snes_memory(BG1HOFS=3, BG2VOFS=lambda line: 7 if line < 50 else 9)
        third = snes_memory(BG1HOFS=3)
        second["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        second["cgram.bin"][2:4] = words(0x1234)
        third["oam.bin"][0] = 41
        third["oam.bin"][512] = 2
        self.write([first, second, third])
        self.assertEqual(self.imports()[2:], (3, []))
        for i, files in enumerate((first, second, third)):
            blocks, _ = unpack(self.out, i, 2082)
            expected = {
                0x101: files["vram.bin"][0x101 * 32 : 0x102 * 32],
                2048: files["cgram.bin"][:32],
                2064: files["oam.bin"][:32],
                2080: files["oam.bin"][512:],
            }
            self.assertEqual(blocks, {at: bytes(data) for at, data in expected.items()})
        # Every frame has both registers from line 0, so that it doesn't depend on the one before
        self.assertEqual(self.changes(0), ([(0, "BG1HOFS", 0), (0, "BG2VOFS", 0)], []))
        self.assertEqual(self.changes(1), ([(0, "BG1HOFS", 3), (0, "BG2VOFS", 7), (50, "BG2VOFS", 9)], []))
        self.assertEqual(self.changes(2), ([(0, "BG1HOFS", 3), (0, "BG2VOFS", 0)], []))

    def test_holds_the_colours_written(self):
        """Each colour's value is held from the first line drawn with it. Of two writes before the same
        line the last counts, and one after the last line's shows nowhere. Frames share equal lists."""
        writes = [(1, 0x111), (1, 0x222), (2, 0x333), (1, 0x444), (2, 0x555)]
        counts = {"counts": lambda line: 0 if line < 8 else 3 if line < 12 else 4}
        frames = [snes_memory(writes, **counts), snes_memory(), snes_memory(writes, **counts)]
        frames[1]["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        self.write(frames)
        self.assertEqual(self.imports()[2:], (3, []))
        expected = [(8, 1, 0x222), (8, 2, 0x333), (12, 1, 0x444)]
        self.assertEqual([self.changes(i) for i in range(3)], [([], expected), ([], []), ([], expected)])
        self.assertEqual((self.out / "changes.bin").stat().st_size, 3 * 6)

    def test_undoes_nothing(self):
        """The dump says what each line was drawn with, so a picture of the frame before differs."""
        first, second = snes_memory(), snes_memory(BG1HOFS=1)
        second["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        self.write([first, second], {1: self.draw(first)})
        self.assertEqual(self.imports()[3], [f"2:{8 * WIDTH}"])
        self.assertEqual(unpack(self.out, 1, 2082)[0][0x101], snes_tile(5))

    def test_compares_5_bits_a_channel(self):
        """Snes9x's sixth bit of green isn't a difference, as in check-scene.py."""
        first, second = snes_memory(), snes_memory(BG1HOFS=1)
        second["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        rows = self.draw(second)
        green = [bytes(v ^ 4 if i % 3 == 1 else v for i, v in enumerate(row)) for row in rows]
        self.write([first, second], {1: green})
        self.assertEqual(self.imports()[3], [])
        shutil.rmtree(self.out)
        self.write([first, second], {1: [bytes(v ^ 8 for v in r) for r in rows]})
        self.assertEqual(self.imports()[3], [f"2:{WIDTH * SNES_HEIGHT}"])

    def test_refuses_what_it_cannot_hold(self):
        def second(**fields):
            files = snes_memory(BG1HOFS=1, **fields)
            files["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
            return files

        vram, oam, fewer, same = second(), second(), second(), snes_memory(BG1HOFS=1)
        vram["vram-writes.bin"] = words(100, 0, 1, 2)
        oam["oam-writes.bin"] = words(100, 0, 1, 2)
        fewer["cgram-writes.bin"] = words(9, 0, 1, 2)
        fewer["line-writes.bin"] = words(0, 0, 0, 0) + words(1, 0, 0, 0) + bytes(222 * 8)
        still = snes_memory()
        still["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        for name, files, reason in (
            ("VRAM writes", vram, "wrote VRAM or OAM while the picture was drawn"),
            ("OAM writes", oam, "wrote VRAM or OAM while the picture was drawn"),
            ("counts that go down", fewer, "counts fewer colour writes on line 2"),
            ("the same memory", same, "VRAM, CGRAM and OAM never change"),
            ("the same registers", still, "changes.bin would be empty"),
            ("direct colour", second(CGWSEL=1, BGMODE=3), "direct colour"),
        ):
            with self.subTest(name):
                # The refused registers can't be drawn, so every dump has the first frame's picture
                self.write([snes_memory(), files], {1: self.draw(snes_memory())})
                self.refuses(reason)

    def test_refuses_other_dumps(self):
        second = snes_memory(BG1HOFS=1)
        second["vram.bin"][0x101 * 32 : 0x102 * 32] = snes_tile(5)
        self.write([snes_memory(), second])
        path = self.dumps / str(FIRST + 1) / "info.txt"
        good = path.read_text()
        path.write_text(good.replace("perLine=yes", "perLine=no"))
        self.refuses("perLine=no, which doesn't say what each line was drawn with")
        path.write_text(good.replace("width=256", "width=512"))
        self.refuses("its width isn't the scene's")
        path.write_text(good)
        (self.assets / "line-writes.bin").write_bytes(words(1, 0, 0, 0) * SNES_HEIGHT)
        self.refuses("isn't the scene's dump")


if __name__ == "__main__":
    unittest.main()
