#!/usr/bin/env python3
"""Tests the Super Nintendo scenes' animation (snes/snes.zgal's AnimateMemory, AnimateRegisters and
AnimatedPalettes) against a redraw on the CPU.

    tests/snes/animation_test.py COMPARE native|web     run from the repository root, by make

A scene's picture can hide a change, behind its scenery say. So the first cases are made-up animations:
frames of random memory, with registers that change on every line and colours written while the picture
is drawn. tools/animation/import-animation.py packs them, the snes_backgrounds program draws them, and
each must match every pixel of tools/dump/check-scene.py's redraw of the frame that was packed.

Then each scene's program draws game frames that the screenshot tests don't capture, with validation. They
include the last frame and the ones after it, when the animation starts again. Each must match every
pixel of the redraw from the memory, registers and colour writes that
assets/animation holds for it, which this file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import importlib.util
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases
from backgrounds_test import colour_math, palette_writes
from sprites_test import random_sprites, with_sprites

spec = importlib.util.spec_from_file_location("import_animation", "tools/animation/import-animation.py")
import_animation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(import_animation)

WIDTH, HEIGHT, FIELDS = 256, 224, 45


def with_first_line_write(case):
    """The case with a colour written before line 0, and only that colour on the line: the backdrop's, at
    full brightness and without colour math."""
    case.rows[0].update(INIDISP=15, TM=0, CGWSEL=0, CGADSUB=0)
    (backdrop,) = struct.unpack_from("<H", case.memory["cgram.bin"])
    write = struct.pack("<4H", 0, 0, 0, backdrop ^ 0x7FFF)
    counts = struct.iter_unpack("<4H", case.memory["line-writes.bin"])
    return case.changed({
        "cgram-writes.bin": write + case.memory["cgram-writes.bin"],
        "line-writes.bin": b"".join(struct.pack("<4H", count + 1, *others) for count, *others in counts),
    })


def made_up_cases():
    """(name, case, expected rows) of made-up animations' frames."""

    def frame(seed, writes):
        case = with_sprites(colour_math(seed), random_sprites(seed, 70), TS=0x1F)
        # The last line adds the fixed colour to everything: it's the last of the frame's changes
        case.rows[-1].update(INIDISP=15, CGWSEL=0, CGADSUB=0x3F)
        return palette_writes(case, seed, writes)

    # The second frame writes no colours
    frames = [with_first_line_write(frame(200, 400)), frame(201, 0), with_first_line_write(frame(202, 700))]
    files = import_animation.pack(import_animation.Snes, [case.files for case in frames])
    files = {f"animation/{name}": data for name, data in files.items()}
    for number in range(1, 5):  # After the third, it starts again
        expected = frames[(number - 1) % 3]
        # What the program loads is the first frame's dump, whichever it draws
        case = frames[0].changed(files)
        case.game_frame = number
        yield f"made-up animation, frame {number}", case, expected.draw()


def options(case):
    return ["--game-frame", str(case.game_frame)]


def frame_files(assets, index):
    """The dump of frame `index` of the animation, from 0, as check-scene.py reads one."""
    names = ("vram.bin", "cgram.bin", "oam.bin", "registers.bin")
    vram, cgram, oam, registers = ((assets / name).read_bytes() for name in names)
    memory = bytearray(vram + cgram + oam)
    for block, data in scene_cases.changing_blocks(assets, index):
        memory[block * 32 : block * 32 + 32] = data

    ranges = struct.unpack_from("<4I", (assets / "animation" / "frames.bin").read_bytes(), index * 16)
    changes = list(struct.iter_unpack("<3H", (assets / "animation" / "changes.bin").read_bytes()))
    # A register's value lasts from its line to the picture's end, or to its next change
    rows = bytearray(registers)
    for line, field, value in changes[ranges[0] : ranges[1]]:
        for row in range(line, HEIGHT):
            struct.pack_into("<H", rows, (row * FIELDS + field) * 2, value)
    # The colours as a dump's writes, and how many of them each line was drawn with
    colours = changes[ranges[2] : ranges[3]]
    writes = b"".join(struct.pack("<4H", line, 0, colour, value) for line, colour, value in colours)
    counts = (sum(line <= row for line, _, _ in colours) for row in range(HEIGHT))
    return {
        "vram.bin": bytes(memory[:65536]),
        "cgram.bin": bytes(memory[65536:66048]),
        "oam.bin": bytes(memory[66048:]),
        "registers.bin": bytes(rows),
        "cgram-writes.bin": writes,
        "line-writes.bin": b"".join(struct.pack("<4H", count, 0, 0, 0) for count in counts),
    }


def draw(files):
    return scene_cases.check_scene.snes(files, WIDTH, HEIGHT)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("native", "web"):
        sys.exit(__doc__)
    made_up = scene_cases.run("SNES animation", "snes_backgrounds", made_up_cases, options, *sys.argv[1:])
    scenes = scene_cases.run_animation("snes", frame_files, draw, WIDTH, HEIGHT, *sys.argv[1:])
    sys.exit(made_up or scenes)
