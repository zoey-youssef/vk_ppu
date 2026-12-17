"""Tests import-scene.py on made-up dumps: python3 tools/dump/test/import-scene-test.py"""

import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "import-scene.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("import_scene", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

INFO = """formatVersion=1
console={console}
core=a_core
libraryVersion=v1 abc
pin=0123456789abcdef0123456789abcdef01234567
recording=/Users/someone/inbox/game-1.gthrec
coreOptions=
frame=1234
width={width}
height={height}
{extra}perLine=no
"""


class ImportScene(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "repo"
        self.dump = Path(directory.name) / "dump"
        self.root.mkdir()
        self.dump.mkdir()

    def write(self, console="Genesis", per_line=False):
        """Writes a good dump, each file filled with a byte of its own; with `per_line`, a
        perLine=yes dump of formatVersion 2, with 3 writes to each memory."""
        for path in self.dump.iterdir():
            path.unlink()
        if console in ("Genesis", "Sega CD"):
            sizes = {"vram.bin": 65536, "cram.bin": 128, "vsram.bin": 80, "registers.bin": 24}
            width, height, extra = 320, 224, ""
            if per_line:
                sizes.update({"line-registers.bin": 224 * 64, "palette-writes.bin": 24,
                              "vram-writes.bin": 24, "vsram-writes.bin": 24, "line-writes.bin": 224 * 8})
                extra = "rows=224\nrowBytes=64\npaletteWrites=3\nvramWrites=3\nvsramWrites=3\n"
        elif console == "SNES":
            sizes = {"vram.bin": 65536, "cgram.bin": 512, "oam.bin": 544, "registers.bin": 224 * 90}
            width, height, extra = 256, 224, "rows=224\nrowBytes=90\nfield=1\n"
            if per_line:
                sizes.update({"cgram-writes.bin": 24, "vram-writes.bin": 24, "oam-writes.bin": 24,
                              "line-writes.bin": 224 * 8})
                extra += "paletteWrites=3\nvramWrites=3\noamWrites=3\n"
        else:
            sizes = {"vram.bin": 65536, "palette.bin": 1024, "sat.bin": 512, "registers.bin": 7744}
            width, height, extra = 256, 242, "firstLine=14\nrows=242\nrowBytes=32\n"
            if per_line:
                sizes.update({"palette-writes.bin": 24, "vram-writes.bin": 24, "line-writes.bin": 242 * 8})
                extra += "paletteWrites=3\nvramWrites=3\n"
        self.files = {name: bytes([i + 1]) * size for i, (name, size) in enumerate(sizes.items())}
        for name, data in self.files.items():
            (self.dump / name).write_bytes(data)
        if console == "Sega CD":  # The CD unit's memory, which isn't imported
            (self.dump / "wordram.bin").write_bytes(b"\xFE" * 262144)
            (self.dump / "asic.bin").write_bytes(b"\xFF" * 56)
        self.png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"pixels"
        (self.dump / "screenshot.png").write_bytes(self.png)
        self.info = INFO.format(console=console, width=width, height=height, extra=extra)
        if per_line:
            self.info = self.info.replace("formatVersion=1", "formatVersion=2")
            self.info = self.info.replace("perLine=no", "perLine=yes")
        (self.dump / "info.txt").write_text(self.info)

    def edit(self, old, new):
        self.assertIn(old, self.info)
        (self.dump / "info.txt").write_text(self.info.replace(old, new))

    def imports(self, scene="game_boss"):
        return tool.import_scene(self.dump, scene, self.root)

    def refuses(self, reason, scene="game_boss"):
        before = sorted(self.root.rglob("*"))
        with self.assertRaisesRegex(tool.Refused, reason):
            self.imports(scene)
        self.assertEqual(sorted(self.root.rglob("*")), before, "a refusal wrote something")

    def test_layout(self):
        systems = (
            ("Genesis", "genesis"), ("Sega CD", "segacd"), ("PC Engine", "pce"),
            ("PC Engine CD", "pcecd"), ("SNES", "snes"),
        )
        for (console, system), per_line in ((s, p) for s in systems for p in (False, True)):
            with self.subTest(console=console, per_line=per_line):
                self.write(console, per_line)
                name = console.replace(" ", "").lower()
                scene = f"{name}_boss{'_lines' if per_line else ''}"
                assets = self.imports(scene)
                self.assertEqual(assets, self.root / system / scene / "assets")
                info = self.info.replace("/Users/someone/inbox/", "")
                self.assertEqual(
                    {path.name: path.read_bytes() for path in assets.iterdir()},
                    {**self.files, "info.txt": info.encode()},
                )
                reference = self.root / "tests" / "reference" / f"{scene}.png"
                self.assertEqual(reference.read_bytes(), self.png)

    def test_format_version(self):
        for new, reason in (
            ("formatVersion=3\n", "formatVersion is 3, and ppu reads 1, 2"),
            ("", "no formatVersion: dump the frame again"),
        ):
            with self.subTest(new):
                self.write()
                self.edit("formatVersion=1\n", new)
                self.refuses(reason)

    def test_recording_paths(self):
        for i, path in enumerate(("game-1.gthrec", "a b/game-1.gthrec/", r"C:\in\game-1.gthrec")):
            with self.subTest(path):
                self.write()
                self.edit("/Users/someone/inbox/game-1.gthrec", path)
                info = (self.imports(f"game_{i}") / "info.txt").read_text()
                self.assertIn("\nrecording=game-1.gthrec\n", info)

    def test_warnings(self):
        self.write()
        self.edit("perLine=no\n", "perLine=no\nwarning=first\nwarning=second\n")
        self.refuses("warnings: first; second")

    def test_info(self):
        self.write()
        for old, new, reason in (
            ("=Genesis", "=Game Boy", "console 'Game Boy'"),
            ("recording=", "rom=", "no recording"),
            ("pin=0123456789abcdef0123456789abcdef01234567", "pin=unpinned", "pinned"),
            ("frame=1234", "frame=", "frame isn't a number"),
            ("width=320", "width=256", "screenshot.png is"),
            ("coreOptions=", "coreOptions=dir=/Users/someone", "commit a path"),
            ("perLine=no", "perLine", "key=value"),
        ):
            with self.subTest(new):
                self.edit(old, new)
                self.refuses(reason)

    def test_files(self):
        self.write("PC Engine")
        (self.dump / "registers.bin").write_bytes(bytes(7712))
        self.refuses("registers.bin is 7712 bytes, not 7744")
        self.write("PC Engine")
        (self.dump / "palette-writes.bin").write_bytes(b"")
        self.refuses("unknown: palette-writes.bin")
        (self.dump / "palette-writes.bin").unlink()
        (self.dump / "sat.bin").unlink()
        self.refuses("missing: sat.bin")
        self.write("PC Engine")
        (self.dump / "screenshot.png").write_bytes(b"GIF89a")
        self.refuses("isn't a PNG")

    def test_sega_cd_memory(self):
        """The dump must have the CD unit's files, though they are left out of the scene."""
        self.write("Sega CD")
        (self.dump / "asic.bin").write_bytes(bytes(54))
        self.refuses("asic.bin is 54 bytes, not 56")
        (self.dump / "wordram.bin").unlink()
        self.refuses("missing: wordram.bin")
        # And a cartridge's dump has none
        self.write()
        (self.dump / "asic.bin").write_bytes(bytes(56))
        self.refuses("unknown: asic.bin")

    def test_per_line_files(self):
        for console in ("Genesis", "Sega CD", "PC Engine", "PC Engine CD", "SNES"):
            with self.subTest(console):
                self.write(console, per_line=True)
                self.edit("vramWrites=3", "vramWrites=2")
                self.refuses("vram-writes.bin is 24 bytes, not 16")
                self.write(console, per_line=True)
                (self.dump / "line-writes.bin").unlink()
                self.refuses("missing: line-writes.bin")
                self.write(console, per_line=True)
                self.edit("perLine=yes", "perLine=no")
                self.refuses("unknown: .*line-writes.bin")
                self.edit("perLine=yes", "perLine=maybe")
                self.refuses("perLine isn't yes or no")

    def test_scene_ids(self):
        self.write()
        for scene in ("game", "Game_boss", "game-boss", "1game_boss", "game_", "../game_boss", ""):
            with self.subTest(scene):
                self.refuses("isn't a scene id", scene)

    def test_existing_scene(self):
        self.write()
        self.imports()
        self.refuses("exists already")
        # The reference's name is shared by every system
        self.write("PC Engine")
        self.refuses("exists already")
        # The assets alone count too
        (self.root / "tests" / "reference" / "game_boss.png").unlink()
        self.write()
        self.refuses("assets exists already")

    def test_command_line(self):
        # A copy of the script imports into the directory it is copied to
        script = self.root / "tools" / "dump" / SCRIPT.name
        script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, script)
        command = [sys.executable, str(script), str(self.dump), "game_boss"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("info.txt", result.stderr)
        self.write()
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(
            result.stdout,
            "Imported genesis/game_boss/assets and tests/reference/game_boss.png\n",
        )
        self.assertTrue((self.root / "genesis/game_boss/assets/vram.bin").exists())

    def test_git_takes_scenes(self):
        """.gitignore ignores *.bin, but not a scene's."""
        for system, *_ in tool.SYSTEMS.values():
            path = f"{system}/game_boss/assets/vram.bin"
            result = subprocess.run(["git", "check-ignore", "-q", path], cwd=tool.ROOT)
            self.assertEqual(result.returncode, 1, f"git ignores {path}")


if __name__ == "__main__":
    unittest.main()
