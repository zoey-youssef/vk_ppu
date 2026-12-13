#!/usr/bin/env python3
"""Tests the Genesis scenes' animation (genesis/genesis.zgal's Animate) against a redraw on the CPU.

    tests/genesis/animation_test.py COMPARE native|web     run from the repository root, by make

Each scene's program draws game frames that the screenshot tests don't capture, with validation. They
include the last frame and the ones after it, when the animation starts again. Each must match every
pixel of tools/dump/check-scene.py's redraw from the memory that assets/animation holds for it, which
this file puts together apart from the shader.

Exits 1 if a frame fails.
"""

import struct
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from png import write_png
from scene_cases import check_scene

SCENES = sorted(path.parents[1].name for path in Path("genesis").glob("*/assets/animation"))


def frame_count(assets):
    return struct.unpack_from("<I", (assets / "animation" / "blocks.bin").read_bytes())[0]


def frame_files(assets, index):
    """The VDP's memory in frame `index` of the animation, from 0."""
    names = ("vram.bin", "cram.bin", "vsram.bin", "registers.bin")
    files = {name: bytearray((assets / name).read_bytes()) for name in names}
    animation = {path.name: path.read_bytes() for path in (assets / "animation").glob("*.bin")}
    _, count = struct.unpack_from("<2I", animation["blocks.bin"])
    for i in range(count):
        (block,) = struct.unpack_from("<H", animation["blocks.bin"], 8 + i * 2)
        (pick,) = struct.unpack_from("<H", animation["picks.bin"], (index * count + i) * 2)
        files["vram.bin"][block * 32 : block * 32 + 32] = animation["contents.bin"][pick * 32 :][:32]
    frame = animation["frames.bin"][index * 28 :][:28]
    files["registers.bin"][:], files["vsram.bin"][:4] = frame[:24], frame[24:]
    return {name: bytes(data) for name, data in files.items()}


def main(compare, kind):
    failed, total = [], 0
    for scene in SCENES:
        assets = Path("genesis") / scene / "assets"
        count = frame_count(assets)
        frames = [count // 6, count // 3 + 1, count, count + 1, count + 2, count + count // 5]
        out = Path("build/screenshots-web" if kind == "web" else "build/screenshots") / "genesis_animation"
        received, expected = out / scene / "received", out / scene / "expected"
        for path in received.glob("*.png"):
            path.unlink()
        program = [f"build/{scene}/{scene}"]
        if kind == "web":
            program = ["node", f"build/web/{scene}/{scene}.zgal.main.js"]
        capture = ["--capture-frames", ",".join(map(str, frames)), "--capture", received, "--validation"]
        ran = subprocess.run([*program, *capture], check=False).returncode == 0
        for frame in frames:
            total += 1
            files = frame_files(assets, (frame - 1) % count)
            image = f"{frame}.png"
            write_png(expected / image, 320, 224, check_scene.genesis(files, 320, 224))
            pair = [compare, expected / image, received / image]
            ok = ran and subprocess.run(pair, check=False).returncode == 0
            print(f"{'ok  ' if ok else 'FAIL'} genesis animation: {scene} frame {frame}", flush=True)
            if not ok:
                failed.append(f"{scene} frame {frame}")
    print(f"genesis animation: {total - len(failed)}/{total} frames ok", end="")
    print(f"; failed: {', '.join(failed)}" if failed else "")
    return 1 if failed or not total else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] in ("native", "web"):
        sys.exit(main(sys.argv[1], sys.argv[2]))
    sys.exit(__doc__)
