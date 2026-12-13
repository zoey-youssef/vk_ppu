#!/usr/bin/env python3
"""Tests the Genesis scenes' animation (genesis/genesis.zgal's Animate) against a redraw on the CPU.

    tests/genesis/animation_test.py COMPARE native|web     run from the repository root, by make

Each scene's program draws game frames that the screenshot tests don't capture, with validation. They
include the last frame and the ones after it, when the animation starts again. Each must match every
pixel of tools/dump/check-scene.py's redraw from the memory that assets/animation holds for it, which
this file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scene_cases


def frame_files(assets, index):
    """The VDP's memory in frame `index` of the animation, from 0."""
    names = ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")
    files = {name: bytearray((assets / name).read_bytes()) for name in names}
    for block, data in scene_cases.changing_blocks(assets, index):
        files["vram.bin"][block * 32 : block * 32 + 32] = data
    frame = (assets / "animation" / "frames.bin").read_bytes()[index * 28 :][:28]
    files["registers.bin"][:], files["vsram.bin"][:4] = frame[:24], frame[24:]
    return {name: bytes(data) for name, data in files.items()}


def draw(files):
    return scene_cases.check_scene.genesis(files, 320, 224)


if __name__ == "__main__":
    scene_cases.animation_main(__doc__, "genesis", frame_files, draw, 320, 224)
