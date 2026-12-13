#!/usr/bin/env python3
"""Makes a Genesis scene's animation from dumps of the frames that follow it.

    tools/genesis/import-animation.py SCENE DUMPS_DIR

SCENE is a committed scene (genesis/<SCENE>/assets), and DUMPS_DIR holds a `gth dump` directory for
each frame, named by the recording's frame number: the scene's own frame, then the ones after it
without a gap. Writes genesis/<SCENE>/assets/animation/, which holds only what changes, in the
layout that genesis/README.md ("Animation") describes.

A dump holds the memory as it was at its frame's end, but the game may write some while the picture
is drawn. What the picture was drawn with is then partly the frame before's. So where a dump doesn't
reproduce its own screenshot (as tools/dump/check-scene.py redraws it), each write since the frame
before is undone if that brings the redraw closer, down to rows of a tile. Every byte is one that the
VDP held in this frame or the one before. Frames that still differ, because one memory can't show a
change partway down the picture, are listed in animation/info.txt with how many pixels do.

Exit status: 0 written, 1 refused, with nothing written. Run it from the repository root. It needs
only Python 3, and takes a few minutes, as it redraws each frame many times.
"""

import argparse
import importlib.util
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True


def load(name):
    """A script of tools/dump as a module (its name has a hyphen, so it can't be imported)."""
    path = Path(__file__).resolve().parent.parent / "dump" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_scene = load("check-scene")
import_scene = load("import-scene")

# The dumps' format is import-scene.py's: the version it reads, and the files' sizes
SIZES = import_scene.SYSTEMS["Genesis"][1]
BLOCK = 32  # The bytes of a tile, and the unit the animation stores VRAM's changes in
ROW = 4  # The bytes of a tile's row, the smallest write to undo
# Registers 19 to 23 only start DMA, and the picture doesn't depend on them
PICTURE_REGISTERS = range(19)


def read_frame(directory, number):
    """A dump's files and its screenshot's (width, height, rows)."""
    info = import_scene.read_info(directory / "info.txt")
    keys = dict(info)
    if keys.get("formatVersion") != import_scene.FORMAT_VERSION:
        raise ValueError(f"{directory}: formatVersion isn't {import_scene.FORMAT_VERSION}")
    if any(key == "warning" for key, _ in info):
        raise ValueError(f"{directory}: the dump has warnings")
    if keys.get("console") != "Genesis" or keys.get("frame") != str(number):
        raise ValueError(f"{directory}: not a Genesis dump of frame {number}")
    files = {name: (directory / name).read_bytes() for name in SIZES}
    for name, size in SIZES.items():
        if len(files[name]) != size:
            raise ValueError(f"{directory}: {name} isn't {size} bytes")
    return files, check_scene.read_png((directory / "screenshot.png").read_bytes()), keys


def different(files, screenshot):
    """The (x, y) of the pixels that a redraw from `files` gets wrong."""
    width, height, rows = screenshot
    picture = check_scene.genesis(files, width, height)
    return {
        (x, y)
        for y in range(height)
        if picture[y] != rows[y]
        for x in range(width)
        if picture[y][x * 3 : x * 3 + 3] != rows[y][x * 3 : x * 3 + 3]
    }


def changed_runs(before, after):
    """The (start, end) bytes of the runs of blocks that differ."""
    runs = []
    for at in range(0, len(after), BLOCK):
        if before[at : at + BLOCK] != after[at : at + BLOCK]:
            if runs and runs[-1][1] == at:
                runs[-1] = runs[-1][0], at + BLOCK
            else:
                runs.append((at, at + BLOCK))
    return runs


def as_drawn(before, files, screenshot):
    """`files` with the writes undone that came too late for the picture, and the number of pixels
    that still differ. `before` is the frame before's files."""
    vram, registers = bytearray(files["vram.bin"]), bytearray(files["registers.bin"])

    def redraw():
        drawn = {**files, "vram.bin": bytes(vram), "registers.bin": bytes(registers)}
        try:
            return different(drawn, screenshot)
        except ValueError:  # Registers the redraw doesn't support
            return None

    wrong = redraw()
    if wrong is None:
        raise ValueError("its registers turn on something check-scene.py doesn't draw")

    for n in PICTURE_REGISTERS:
        if wrong and registers[n] != before["registers.bin"][n]:
            registers[n] = before["registers.bin"][n]
            now = redraw()
            if now is not None and len(now) < len(wrong):
                wrong = now
            else:
                registers[n] = files["registers.bin"][n]

    def swap(start, end, parts):
        """Exchanges bytes start to end for the other frame's if that's closer, or if not and `parts`,
        does so for parts of them."""
        nonlocal wrong
        kept, old = vram[start:end], before["vram.bin"][start:end]
        if old == files["vram.bin"][start:end]:
            return
        vram[start:end] = files["vram.bin"][start:end] if kept == old else old
        now = redraw()
        fixed, broken = wrong - now, now - wrong
        if len(now) < len(wrong):
            wrong = now
        else:
            vram[start:end] = kept
        if parts and fixed and broken and end - start > ROW:
            middle = start + max(ROW, (end - start) // (2 * ROW) * ROW)
            swap(start, middle, parts)
            swap(middle, end, parts)

    # Whole writes first, as most are, then parts of those that landed while they were being drawn.
    # Each again while it helps: undoing one can show that another was undone wrongly.
    runs = changed_runs(before["vram.bin"], files["vram.bin"])
    for parts in (False, True):
        last = None
        while wrong and (last is None or len(wrong) < last):
            last = len(wrong)
            for start, end in runs:
                if wrong:
                    swap(start, end, parts)
    return {**files, "vram.bin": bytes(vram), "registers.bin": bytes(registers)}, len(wrong)


def drawn_frame(job):
    """(files, different pixels) of frame `number` of the dumps in `dumps`, as it was drawn."""
    dumps, number, first = job
    files, screenshot, _ = read_frame(dumps / str(number), number)
    if number == first:
        return files, len(different(files, screenshot))
    before = read_frame(dumps / str(number - 1), number - 1)[0]
    try:
        return as_drawn(before, files, screenshot)
    except ValueError as error:
        raise ValueError(f"{dumps / str(number)}: {error}") from error


def pack(frames):
    """The animation's files from each frame's files."""
    first = frames[0]
    for files in frames:
        if files["cram.bin"] != first["cram.bin"]:
            raise ValueError("the colours change, which the animation doesn't hold")
        if files["vsram.bin"][4:] != first["vsram.bin"][4:]:
            raise ValueError("the columns' vertical scrolls change, which the animation doesn't hold")

    def block(files, at):
        return files["vram.bin"][at * BLOCK : (at + 1) * BLOCK]

    blocks = [
        at
        for at in range(SIZES["vram.bin"] // BLOCK)
        if any(block(files, at) != block(first, at) for files in frames)
    ]
    contents, picks = {}, []
    for files in frames:
        for at in blocks:
            picks.append(contents.setdefault(block(files, at), len(contents)))
    if len(contents) > 0xFFFF:
        raise ValueError("the blocks have more than 65535 different contents")
    unused = [0] * (SIZES["vram.bin"] // BLOCK - len(blocks))
    return {
        "frames.bin": b"".join(f["registers.bin"] + f["vsram.bin"][:4] for f in frames),
        "blocks.bin": struct.pack("<2I2048H", len(frames), len(blocks), *blocks, *unused),
        "contents.bin": b"".join(contents),
        "picks.bin": struct.pack(f"<{len(picks)}H", *picks),
    }


def import_animation(scene, dumps, root):
    assets = root / "genesis" / scene / "assets"
    if not (assets / "info.txt").is_file():
        raise ValueError(f"no scene {scene} ({assets})")
    out = assets / "animation"
    if out.exists():
        raise ValueError(f"{out} exists: delete it to import the animation again")
    scene_info = dict(import_scene.read_info(assets / "info.txt"))
    first = int(scene_info["frame"])
    numbers = sorted(int(path.name) for path in dumps.iterdir() if path.name.isdigit())
    if len(numbers) < 2 or numbers != list(range(first, first + len(numbers))):
        raise ValueError(f"{dumps} doesn't hold frame {first} and the ones after it, without a gap")
    for number in numbers:
        keys = read_frame(dumps / str(number), number)[2]
        for key in ("pin", "width", "height"):
            if keys.get(key) != scene_info[key]:
                raise ValueError(f"{dumps / str(number)}: its {key} isn't the scene's")
        if Path(keys.get("recording", "")).name != scene_info["recording"]:
            raise ValueError(f"{dumps / str(number)}: not from the scene's recording")
    if any((assets / name).read_bytes() != (dumps / str(first) / name).read_bytes() for name in SIZES):
        raise ValueError(f"{dumps / str(first)} isn't the scene's dump")

    with ProcessPoolExecutor() as workers:
        drawn = list(workers.map(drawn_frame, [(dumps, number, first) for number in numbers]))
    files = pack([files for files, _ in drawn])
    # Frames count from 1, as the program's do
    differing = [f"{i}:{count}" for i, (_, count) in enumerate(drawn, 1) if count]
    info = [
        f"recording={scene_info['recording']}",
        f"frames={numbers[0]}-{numbers[-1]}",
        f"differentPixels={','.join(differing)}",
    ]
    out.mkdir()
    for name, data in files.items():
        (out / name).write_bytes(data)
    (out / "info.txt").write_text("\n".join(info) + "\n", encoding="utf-8")
    return out, sum(map(len, files.values())), len(drawn), differing


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("scene", metavar="SCENE")
    parser.add_argument("dumps", type=Path, metavar="DUMPS_DIR")
    args = parser.parse_args()
    try:
        out, size, count, differing = import_animation(args.scene, args.dumps, Path("."))
    except (import_scene.Refused, OSError, ValueError, KeyError, IndexError, struct.error) as error:
        print(f"import-animation.py: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {out}: {count} frames, {size} bytes")
    print(f"  frames that differ from the emulator (frame:pixels): {', '.join(differing) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
