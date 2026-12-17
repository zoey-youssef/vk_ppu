#!/usr/bin/env python3
"""Tests the Genesis scenes' animation (genesis/genesis.zgal's AnimateMemory and AnimateRegisters, and
the VRAM writes that Vdp applies line by line) against a redraw on the CPU.

    tests/genesis/animation_test.py COMPARE native|web     run from the repository root, by make

A scene's picture can hide a change, and few of its frames write VRAM while they are drawn. So the
first cases are made-up animations: frames of random memory and scrolls, with writes all over VRAM down
the picture. tools/animation/import-animation.py packs them, the genesis_planes program draws them, and
each must match every pixel of tools/dump/check-scene.py's redraw of the frame that was packed.

Then each scene's program, the Sega CD's too, draws game frames that the screenshot tests don't capture,
with validation. They include the last frame, the ones after it, when the animation starts again, and
frames with VRAM writes while their picture is drawn, up to MOST_WITH_WRITES of them. Each must match
every pixel of the redraw from the memory, registers and writes that assets/animation holds for it, which
this file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import importlib.util
import random
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import planes_test
import scene_cases
from sprites_test import grid, with_sprites

spec = importlib.util.spec_from_file_location("import_animation", "tools/animation/import-animation.py")
import_animation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(import_animation)

WIDTH, HEIGHT = 320, 224
NAMES = ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")
MOST_WITH_WRITES = 24  # Of a scene: a game may write in every frame


class Frame:
    """A made-up frame of an animation: a case of planes_test.py, and the (line, word, value) of its
    VRAM writes, by line."""

    def __init__(self, case, writes):
        self.width, self.height = case.width, case.height
        self.files = {name: bytes(data) for name, data in case.files.items()} | dumped_writes(writes)

    def draw(self):
        return scene_cases.check_scene.genesis(self.files, self.width, self.height)


def dumped_writes(writes):
    """The files of a perLine=yes dump that say what was written: each write is in the memory from its
    line on."""
    counts = [sum(line <= y for line, _, _ in writes) for y in range(HEIGHT)]
    return {
        "vram-writes.bin": b"".join(struct.pack("<4H", line, 0, word, value) for line, word, value in writes),
        "line-writes.bin": b"".join(struct.pack("<4H", 0, n, 0, n) for n in counts),
    }


def random_writes(seed, count):
    """`count` writes to what a random case's picture is drawn from: plane A's and B's maps, the window's, the
    horizontal scrolls, and tiles. Some words are written twice, the second time with another value."""
    source = random.Random(seed)
    areas = ((0x0000, 0x1000), (0x4000, 0x5000), (0xB000, 0xB800), (planes_test.HSCROLL, 0xC380), (0, 0xC380))
    words = [source.randrange(*source.choice(areas)) // 2 for _ in range(count - count // 4)]
    words += source.sample(words, count // 4)
    source.shuffle(words)
    # The first lines and the last have some too
    lines = sorted([0, 1, HEIGHT - 1] + [source.randrange(HEIGHT) for _ in range(count - 3)])
    return [(line, word, source.randrange(65536)) for line, word in zip(lines, words)]


def with_last_line_scroll(case, writes):
    """The writes, then one that moves plane B by 16 pixels on the last line: whatever else the frame
    holds, its picture shows whether its last write was applied."""
    by_line = case.files["registers.bin"][11] & 3 == 3
    word = planes_test.HSCROLL // 2 + (HEIGHT - 1 if by_line else 0) * 2 + 1
    value = ([case.word("vram.bin", word)] + [v for _, at, v in writes if at == word])[-1]
    return [*writes, (HEIGHT - 1, word, value ^ 16)]


def made_up_cases():
    """(name, case, expected rows) of made-up animations' frames."""

    def frame(seed, writes, **registers):
        case = planes_test.random_case(seed, **registers)
        case = with_sprites(case, grid(seed, 60, 10, 31, 34, 3, 4))
        return Frame(case, with_last_line_scroll(case, random_writes(seed, writes - 1)) if writes else [])

    # Colours, scrolls and registers all differ between the frames. The second writes nothing, and the
    # third has the most writes there's room for. Columns scroll only with whole-column scrolls, as the
    # redraw leaves out the partial column (planes_test.py).
    columns = with_sprites(
        planes_test.hscrolls(planes_test.random_case(303, scroll=4), 0x50, 0x120), grid(303, 60, 10, 31, 34, 3, 4)
    )
    plain = [(line, word, value) for line, word, value in random_writes(303, 200)
             if word * 2 not in range(planes_test.HSCROLL, 0xC400)]
    frames = [
        frame(300, 100, scroll=3, window_y=6),
        frame(301, 0, scroll=2),
        frame(302, 256, scroll=3, window_x=0x8C),
        Frame(columns, with_last_line_scroll(columns, plain)),
    ]
    files = import_animation.pack(import_animation.Genesis, [case.files for case in frames])
    files = {f"animation/{name}": data for name, data in files.items()}
    for number in range(1, len(frames) + 2):  # After the last, it starts again
        # What the program loads is the first frame's dump, whichever it draws
        case = planes_test.Case(frames[0].files)
        case.files |= files
        case.game_frame = number
        yield f"made-up animation, frame {number}", case, frames[(number - 1) % len(frames)].draw()


def options(case):
    return [*planes_test.options(case), "--game-frame", str(case.game_frame)]


def animation_frames(assets):
    """The registers, first write and last write's end of each frame of the animation."""
    return list(struct.iter_unpack("<24s2I", (assets / "animation" / "frames.bin").read_bytes()))


def frame_files(assets, index):
    """The dump of frame `index` of the animation, from 0, as check-scene.py reads one."""
    vram, cram, vsram = ((assets / name).read_bytes() for name in NAMES[:3])
    memory = bytearray(vram + cram + vsram + bytes(16))
    for block, data in scene_cases.changing_blocks(assets, index):
        memory[block * 32 : block * 32 + 32] = data
    registers, first, end = animation_frames(assets)[index]
    changes = list(struct.iter_unpack("<3H", (assets / "animation" / "changes.bin").read_bytes()))
    return {
        "vram.bin": bytes(memory[:65536]),
        "cram.bin": bytes(memory[65536:65664]),
        "vsram.bin": bytes(memory[65664:65744]),
        "registers.bin": registers,
        **dumped_writes(changes[first:end]),
    }


def frames_with_writes(assets):
    """Those that write VRAM while they are drawn, or MOST_WITH_WRITES spread evenly among them."""
    frames = [i for i, (_, first, end) in enumerate(animation_frames(assets), 1) if end > first]
    if len(frames) <= MOST_WITH_WRITES:
        return frames
    return [frames[i * len(frames) // MOST_WITH_WRITES] for i in range(MOST_WITH_WRITES)]


def draw(files):
    return scene_cases.check_scene.genesis(files, WIDTH, HEIGHT)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("native", "web"):
        sys.exit(__doc__)
    made_up = scene_cases.run("Genesis animation", "genesis_planes", made_up_cases, options, *sys.argv[1:])
    scenes = [
        scene_cases.run_animation(
            system, frame_files, draw, WIDTH, HEIGHT, *sys.argv[1:], more_frames=frames_with_writes
        )
        for system in ("genesis", "segacd")
    ]
    sys.exit(made_up or max(scenes))
