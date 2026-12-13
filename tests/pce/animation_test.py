#!/usr/bin/env python3
"""Tests the PC Engine scenes' animation (pce/pce.zgal's Animate) against a redraw on the CPU.

    tests/pce/animation_test.py COMPARE native|web     run from the repository root, by make

Each scene's program draws game frames that the screenshot tests don't capture, with validation. They
include the last frame and the ones after it, when the animation starts again. Each must match every
pixel of tools/dump/check-scene.py's redraw from the memory that assets/animation holds for it, which
this file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases


def frame_files(assets, index):
    """The chips' memories in frame `index` of the animation, from 0."""
    names = ("vram.bin", "palette.bin", "sat.bin", "registers.bin")
    vram, palette, sat, registers = ((assets / name).read_bytes() for name in names)
    memory = bytearray(vram + palette + sat)
    for block, data in scene_cases.changing_blocks(assets, index):
        memory[block * 32 : block * 32 + 32] = data
    frames = (assets / "animation" / "frames.bin").read_bytes()
    scroll = struct.unpack_from("<2H", frames, index * 4)
    rows = bytearray()
    for row in struct.iter_unpack("<16H", registers):
        displayed, line = row[12] & 8, row[13]
        drawn = scroll[0], (scroll[1] + line) % 512 if displayed else scroll[1]
        rows += struct.pack("<16H", *row[:2], *scroll, *row[4:10], *drawn, *row[12:])
    at = len(vram) + len(palette)
    return dict(zip(names, map(bytes, (memory[: len(vram)], memory[len(vram) : at], memory[at:], rows))))


def draw(files):
    return scene_cases.check_scene.pc_engine(files, 256, 242)


if __name__ == "__main__":
    scene_cases.animation_main(__doc__, "pce", frame_files, draw, 256, 242)
