#!/usr/bin/env python3
"""Tests the PC Engine's and PC Engine CD's scenes' animation (pce/pce.zgal's AnimateMemory and
AnimateRegisters) against a redraw on the CPU.

    tests/pce/animation_test.py COMPARE native|web     run from the repository root, by make

The scenes' registers change little from line to line, so the first cases are made-up animations:
frames of random memory whose scroll, layers, tile map size and display change down the picture.
tools/animation/import-animation.py packs them, the pce_background program draws them, and each must
match every pixel of tools/dump/check-scene.py's redraw of the frame that was packed.

Then each scene's program draws game frames that the screenshot tests don't capture, with validation.
They include the last frame and the ones after it, when the animation starts again. Each must match
every pixel of the redraw from the memory and registers that assets/animation holds for it, which this
file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import importlib.util
import random
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import background_test
import scene_cases
from background_test import BACKGROUND, DISPLAYED, NAMES, SPRITES, display_width, random_case
from sprites_test import random_sprites, with_sprites

spec = importlib.util.spec_from_file_location("import_animation", "tools/animation/import-animation.py")
import_animation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(import_animation)

WIDTH, HEIGHT = 256, 242


def in_strips(case, seed):
    """The case with strips of 1 to 30 lines. Each has its own scroll, layers and tile map size, and is
    in the display or not."""
    source = random.Random(seed)
    strips = []
    while len(strips) < HEIGHT:
        x, y, size = source.randrange(0x400), source.randrange(0x200), source.randrange(8) << 4
        layers = source.choice((BACKGROUND, SPRITES, BACKGROUND | SPRITES, BACKGROUND | SPRITES))
        flags = layers | (DISPLAYED if source.random() < 0.9 else 0)
        for down in range(source.randint(1, 30)):
            strips.append((x, y + down & 0x1FF if flags & DISPLAYED else y, flags, size))
    fields = ("SCROLL_X", "SCROLL_Y", "FLAGS", "MWR")
    return case.changed(
        **{field: lambda row, at=at: strips[row][at] for at, field in enumerate(fields)}
    )


def made_up_cases():
    """(name, case, expected rows) of a made-up animation's frames."""

    def frame(seed):
        return with_sprites(random_case(seed), random_sprites(seed))

    bordered = frame(52)
    bordered = bordered.changed(
        FLAGS=lambda row: BACKGROUND | SPRITES | (DISPLAYED if 11 <= row < 203 else 0),
        SCROLL_X=40,
        SCROLL_Y=lambda row: 400 + row - 11 & 0x1FF if 11 <= row < 203 else 400,
        LINE=lambda row: row - 11 if 11 <= row < 203 else 0,
    )
    frames = [(case, case.draw()) for case in (frame(50), in_strips(frame(51), 51), bordered)]
    frames += [display_width(in_strips(frame(53), 53), 24)]  # Narrower than the others
    files = import_animation.pack(import_animation.PcEngine, [case.files for case, _ in frames])
    files = {f"animation/{name}": data for name, data in files.items()}
    for number in range(1, len(frames) + 2):  # After the last, it starts again
        yield (
            f"made-up animation, frame {number}",
            AnimationCase(frames[0][0].files | files, number),
            frames[(number - 1) % len(frames)][1],
        )


class AnimationCase:
    """What the program loads: the first frame's dump and the animation, whichever frame it draws."""

    width, height = WIDTH, HEIGHT

    def __init__(self, files, game_frame):
        self.files, self.game_frame = files, game_frame


def options(case):
    return [*background_test.options(case), "--game-frame", str(case.game_frame)]


def frame_files(assets, index):
    """The chips' memories in frame `index` of the animation, from 0."""
    vram, palette, sat, registers = ((assets / name).read_bytes() for name in NAMES)
    memory = bytearray(vram + palette + sat)
    for block, data in scene_cases.changing_blocks(assets, index):
        memory[block * 32 : block * 32 + 32] = data
    first, end = struct.unpack_from("<2I", (assets / "animation" / "frames.bin").read_bytes(), index * 8)
    strips = list(struct.iter_unpack("<7H", (assets / "animation" / "strips.bin").read_bytes()))[first:end]
    rows = bytearray()
    for y, row in enumerate(struct.iter_unpack("<16H", registers)):
        top, scroll_x, scroll_y, flags, line, memory_width, display = [s for s in strips if s[0] <= y][-1]
        if flags & DISPLAYED:
            scroll_y, line = (scroll_y + y - top) % 512, line + y - top
        drawn = scroll_x, scroll_y, flags, line, memory_width
        rows += struct.pack("<16H", *row[:6], display, *row[7:10], *drawn, row[15])
    at = len(vram) + len(palette)
    return dict(zip(NAMES, map(bytes, (memory[: len(vram)], memory[len(vram) : at], memory[at:], rows))))


def draw(files):
    return scene_cases.check_scene.pc_engine(files, WIDTH, HEIGHT)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("native", "web"):
        sys.exit(__doc__)
    made_up = scene_cases.run("PC Engine animation", "pce_background", made_up_cases, options, *sys.argv[1:])
    scenes = [
        scene_cases.run_animation(system, frame_files, draw, WIDTH, HEIGHT, *sys.argv[1:])
        for system in ("pce", "pcecd")
    ]
    sys.exit(made_up or max(scenes))
