#!/usr/bin/env python3
"""Makes a scene's animation from dumps of the frames that follow it.

    tools/animation/import-animation.py SCENE DUMPS_DIR

SCENE is a committed scene (<system>/<SCENE>/assets), and DUMPS_DIR holds a `gth dump` directory for
each frame, named by the recording's frame number: the scene's own frame, then the ones after it
without a gap. Writes <system>/<SCENE>/assets/animation/, which holds only what changes, in the
layout that the system's README.md ("Animation") describes.

A perLine=yes dump says what each line was drawn with. On Genesis and Sega CD the game may then write
VRAM while the picture is drawn, which the animation holds line by line, but not the sprite table,
colours, vertical scrolls or registers, except those that only run DMA. On SNES, whose dumps must be
perLine=yes, the registers may change from line to line, and the game may write colours while the
picture is drawn (an HDMA gradient): the animation holds both, and VRAM or OAM writes are refused. On
PC Engine and PC Engine CD the registers may change from line to line too. The game may write memory
while the picture is drawn only where that doesn't show in it, as when it writes the copy of the sprite
table that the chip takes afterwards: the animation holds the memory as the picture started.

A perLine=no dump holds the memory as it was at its frame's end, but the game may have written some
while the picture was drawn. What the picture was drawn with is then partly the frame before's. So
where such a dump doesn't reproduce its own screenshot (as tools/dump/check-scene.py redraws it), each
write since the frame before is undone if that brings the redraw closer, down to part of a tile.
Every byte is one that the video chip held in this frame or the one before.

Frames that still differ, because the animation can't show a change partway down the picture, are
listed in animation/info.txt with how many pixels do.

Exit status: 0 written, 1 refused, with nothing written. Run it from the repository root. It needs
only Python 3, and takes a few minutes, as it redraws each frame (many times where it undoes writes).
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

# The unit the animation stores changes in, which is the size of a tile (of 4 bits a pixel) everywhere
BLOCK = 32


class System:
    """What the systems have in common, unless they say otherwise."""

    # The dump's files that the animation is made from, besides those in import_scene.SYSTEMS
    per_line = ()
    # Whether it takes perLine=no dumps, which hold the memory as the frame ended: some writes may have
    # missed the picture
    late_writes = True
    # The bits of each channel that are compared with the screenshot, as check-scene.py does
    bits = 0xFF

    @classmethod
    def held(cls, files, width, height):
        """What the animation is made from, of a perLine=yes dump's files. Raises ValueError if the
        picture depends on more."""
        return files


class Genesis(System):
    """What an animation of a Genesis scene holds, and what may be undone in its dumps."""

    blocks = (65536 + 128 + 96) // BLOCK  # The size of memory() in blocks
    per_line = ("line-writes.bin", "vram-writes.bin")
    refused = "colours or vertical scrolls"
    most_writes = 256  # While a picture is drawn: the room in genesis/genesis.zgal's VramWrites
    step = 4  # The bytes of a tile's row, the smallest write to VRAM to undo
    # Registers 19 to 23 only start DMA, and the picture doesn't depend on them
    picture_registers = range(19)
    draw = staticmethod(check_scene.genesis)

    @classmethod
    def drawn_with(cls, registers):
        """The registers that a line's picture depends on: not 19 to 23, nor register 1's bit 4, which
        turns DMA on."""
        return registers[0], registers[1] & ~0x10, *registers[2 : cls.picture_registers.stop]

    @staticmethod
    def memory(files):
        """What the animation holds the changing blocks of. VSRAM's 80 bytes are filled up to a block."""
        return files["vram.bin"] + files["cram.bin"] + files["vsram.bin"] + bytes(16)

    @classmethod
    def vram_writes(cls, files):
        """The (line, word, value) of VRAM's writes while the picture was drawn: the line is the first
        one drawn with it. Those after the last line's show nowhere, and are in the next frame's
        memory. A perLine=no dump has none."""
        if "line-writes.bin" not in files:
            return []
        writes = list(struct.iter_unpack("<4H", files["vram-writes.bin"]))
        changes = []
        for line, (_, count, *_) in enumerate(struct.iter_unpack("<4H", files["line-writes.bin"])):
            if not len(changes) <= count <= len(writes):
                raise ValueError(f"line-writes.bin's count of VRAM writes on line {line} is wrong")
            changes += [(line, word, value) for _, _, word, value in writes[len(changes) : count]]
        if len(changes) > cls.most_writes:
            raise ValueError(f"the game wrote {len(changes)} words of VRAM while the picture was drawn,"
                             f" and the animation holds {cls.most_writes} a frame")
        registers = files["registers.bin"]
        h40 = registers[12] & 0x81
        table = (registers[5] & (0x7E if h40 else 0x7F)) << 9
        if any(table <= word * 2 < table + (640 if h40 else 512) for _, word, _ in changes):
            raise ValueError("the game wrote the sprite table while the picture was drawn,"
                             " which the animation doesn't hold")
        return changes

    @classmethod
    def frame_files(cls, frames):
        """frames.bin has each frame's registers, and which of changes.bin are its VRAM writes."""
        rows, changes = [], []
        for files in frames:
            first = len(changes)
            try:
                changes += cls.vram_writes(files)
            except ValueError as error:
                raise ValueError(f"frame {len(rows) + 1} of the animation: {error}") from None
            rows.append(files["registers.bin"] + struct.pack("<2I", first, len(changes)))
        # The renderer can't load an empty file, so without writes there's one that is no frame's
        changes = changes or [(0, 0, 0)]
        return {
            "frames.bin": b"".join(rows),
            "changes.bin": b"".join(struct.pack("<3H", *change) for change in changes),
        }


class PcEngine(System):
    """As Genesis, for a PC Engine or PC Engine CD scene."""

    blocks = (65536 + 1024 + 512) // BLOCK
    per_line = ("line-writes.bin", "palette-writes.bin", "vram-writes.bin")
    step = 2  # A word, which is what the game writes
    # Only writes to VRAM are undone: in Gunhed's dumps nothing else comes too late for the picture
    picture_registers = ()
    draw = staticmethod(check_scene.pc_engine)

    @staticmethod
    def memory(files):
        return files["vram.bin"] + files["palette.bin"] + files["sat.bin"]

    @classmethod
    def held(cls, files, width, height):
        """The files without the writes while the picture was drawn, which mustn't show in it."""
        started = {name: data for name, data in files.items() if name not in cls.per_line}
        written = files["palette-writes.bin"] or files["vram-writes.bin"]
        if written and cls.draw(started, width, height) != cls.draw(files, width, height):
            raise ValueError("the game wrote memory while the picture was drawn, and it shows in the"
                             " picture, which the animation doesn't hold")
        return started

    @staticmethod
    def strips(files):
        """The frame's strips: lines one after the other whose registers are the first one's, but that
        the background's row and the line's number count up in the display. Each is its first line,
        then that line's x and y scrolls, flags, number, MWR and HDR, which are all the registers that
        the picture is drawn from."""
        strips = []
        for line, row in enumerate(struct.iter_unpack("<16H", files["registers.bin"])):
            state = (*row[10:15], row[6])
            if strips:
                first, scroll_x, scroll_y, flags, number, *sizes = strips[-1]
                down = line - first if flags & 8 else 0
                y = scroll_y + down & 0x1FF if flags & 8 else scroll_y
                if state == (scroll_x, y, flags, number + down & 0xFFFF, *sizes):
                    continue
            strips.append((line, *state))
        return strips

    @classmethod
    def frame_files(cls, frames):
        """frames.bin says which of strips.bin are each frame's. Frames share lists of them."""
        rows = (row for files in frames for row in struct.iter_unpack("<16H", files["registers.bin"]))
        if len({row[15] for row in rows}) > 1:
            raise ValueError("the VCE's control register changes, which the animation doesn't hold")
        strips, places, ranges = [], {}, []
        for files in frames:
            found = tuple(cls.strips(files))
            if found not in places:
                places[found] = len(strips)
                strips += found
            ranges += places[found], places[found] + len(found)
        return {
            "frames.bin": struct.pack(f"<{len(ranges)}I", *ranges),
            "strips.bin": b"".join(struct.pack("<7H", *strip) for strip in strips),
        }


class Snes(System):
    """As Genesis, for a Super Nintendo scene."""

    blocks = (65536 + 512 + 544) // BLOCK
    per_line = ("line-writes.bin", "cgram-writes.bin")
    refused = "VRAM or OAM"
    late_writes = False
    bits = check_scene.SYSTEMS["SNES"][2]
    draw = staticmethod(check_scene.snes)

    @staticmethod
    def memory(files):
        return files["vram.bin"] + files["cgram.bin"] + files["oam.bin"]

    @staticmethod
    def rows(files):
        """Each line's registers."""
        return list(struct.iter_unpack(f"<{len(check_scene.SNES_FIELDS)}H", files["registers.bin"]))

    @staticmethod
    def colour_changes(files):
        """The (line, colour, value) of the colours written while the picture was drawn: the line is
        the first one drawn with it. Writes that came after the last line's show nowhere."""
        writes = list(struct.iter_unpack("<4H", files["cgram-writes.bin"]))
        changes, done = {}, 0
        for line, (count, *_) in enumerate(struct.iter_unpack("<4H", files["line-writes.bin"])):
            if count < done:
                raise ValueError(f"line-writes.bin counts fewer colour writes on line {line} than before it")
            for _, _, index, value in writes[done:count]:
                changes[line, index] = value  # The last write of a colour before a line is what shows
            done = count
        return [(*key, value) for key, value in changes.items()]

    @classmethod
    def frame_files(cls, frames):
        """changes.bin holds lists of (line, what, value), by line: what has that value from that line
        on. frames.bin says which of it is each frame's: its registers' list, by field, with every
        field that changes over the animation from line 0 on, then its colours'. Frames share lists."""
        # The renderer can't load an empty file
        if all(cls.memory(files) == cls.memory(frames[0]) for files in frames):
            raise ValueError("VRAM, CGRAM and OAM never change, so there are no blocks to hold")
        rows = [cls.rows(files) for files in frames]
        columns = [list(zip(*lines)) for lines in rows]  # Each field's values, by line
        fields = [
            field
            for field in range(len(check_scene.SNES_FIELDS))
            if any(frame[field] != columns[0][field] for frame in columns)
        ]
        changes, places, ranges = [], {}, []
        for files, lines in zip(frames, rows):
            registers = [
                (line, field, row[field])
                for line, row in enumerate(lines)
                for field in fields
                if line == 0 or row[field] != lines[line - 1][field]
            ]
            for found in (registers, cls.colour_changes(files)):
                if tuple(found) not in places:
                    places[tuple(found)] = len(changes)
                    changes += found
                first = places[tuple(found)]
                ranges += first, first + len(found)
        if not changes:
            raise ValueError("no register changes and no colour is written, so changes.bin would be empty")
        return {
            "frames.bin": struct.pack(f"<{len(ranges)}I", *ranges),
            "changes.bin": b"".join(struct.pack("<3H", *change) for change in changes),
        }


# By info.txt's console, as in import-scene.py, which has the dumps' format: the version it reads,
# and each system's directory and files
SYSTEMS = {
    "Genesis": Genesis,
    "Sega CD": Genesis,
    "PC Engine": PcEngine,
    "PC Engine CD": PcEngine,
    "SNES": Snes,
}


def read_frame(directory, number, console):
    """A dump's files and its screenshot's (width, height, rows)."""
    info = import_scene.read_info(directory / "info.txt")
    keys = dict(info)
    if keys.get("formatVersion") not in import_scene.FORMAT_VERSIONS:
        raise ValueError(f"{directory}: formatVersion isn't {' or '.join(import_scene.FORMAT_VERSIONS)}")
    if any(key == "warning" for key, _ in info):
        raise ValueError(f"{directory}: the dump has warnings")
    if keys.get("console") != console or keys.get("frame") != str(number):
        raise ValueError(f"{directory}: not a {console} dump of frame {number}")
    try:
        sizes = import_scene.file_sizes(keys)
    except import_scene.Refused as error:
        raise ValueError(f"{directory}: {error}") from None
    files = {name: (directory / name).read_bytes() for name in sizes}
    for name, size in sizes.items():
        if len(files[name]) != size:
            raise ValueError(f"{directory}: {name} isn't {size} bytes")
    system = SYSTEMS[console]
    if not system.late_writes and keys["perLine"] != "yes":
        raise ValueError(f"{directory}: perLine=no, which doesn't say what each line was drawn with")
    # A perLine=yes dump holds the memory as the display started, and the animation one memory a frame,
    # so nothing may change while the picture is drawn but what the system's per_line files say
    allowed = ("line-writes.bin", *system.per_line)
    if any(files[name] for name in sizes if name.endswith("-writes.bin") and name not in allowed):
        raise ValueError(f"{directory}: the game wrote {system.refused} while the picture was drawn"
                         " (perLine=yes), which the animation doesn't hold")
    if "line-registers.bin" in files:
        rows = files.pop("line-registers.bin")
        width = import_scene.number(keys, "rowBytes")
        frame = system.drawn_with(files["registers.bin"])
        if any(system.drawn_with(rows[at : at + 48 : 2]) != frame for at in range(0, len(rows), width)):
            raise ValueError(f"{directory}: the registers change while the picture is drawn (perLine=yes),"
                             " which the animation doesn't hold yet")
    kept = (*import_scene.SYSTEMS[console][1], *system.per_line)
    files = {name: data for name, data in files.items() if name in kept}
    return files, check_scene.read_png((directory / "screenshot.png").read_bytes()), keys


def different(system, files, screenshot):
    """The (x, y) of the pixels that a redraw from `files` gets wrong."""
    width, height, rows = screenshot
    picture = system.draw(files, width, height)
    if system.bits != 0xFF:
        table = bytes(i & system.bits for i in range(256))
        picture, rows = ([row.translate(table) for row in lines] for lines in (picture, rows))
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


def as_drawn(system, before, files, screenshot):
    """`files` with the writes undone that came too late for the picture, and the number of pixels
    that still differ. `before` is the frame before's files."""
    vram, registers = bytearray(files["vram.bin"]), bytearray(files["registers.bin"])

    def redraw():
        drawn = {**files, "vram.bin": bytes(vram), "registers.bin": bytes(registers)}
        try:
            return different(system, drawn, screenshot)
        except ValueError:  # Registers the redraw doesn't support
            return None

    wrong = redraw()
    if wrong is None:
        raise ValueError("its registers turn on something check-scene.py doesn't draw")

    for n in system.picture_registers:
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
        if parts and fixed and broken and end - start > system.step:
            middle = start + max(system.step, (end - start) // (2 * system.step) * system.step)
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
    """(files, different pixels) of frame `number` of the dumps in `dumps`, as the animation draws it."""
    dumps, number, first, console = job
    files, screenshot, _ = read_frame(dumps / str(number), number, console)
    system = SYSTEMS[console]
    try:
        # A dump that says what each line was drawn with has nothing to undo
        if "line-writes.bin" in files:
            files = system.held(files, *screenshot[:2])
            return files, len(different(system, files, screenshot))
        if number == first:
            return files, len(different(system, files, screenshot))
        before = read_frame(dumps / str(number - 1), number - 1, console)[0]
        return as_drawn(system, before, files, screenshot)
    except ValueError as error:
        raise ValueError(f"{dumps / str(number)}: {error}") from error


def pack(system, frames):
    """The animation's files from each frame's files."""
    others = system.frame_files(frames)
    memories = [system.memory(files) for files in frames]

    def block(memory, at):
        return memory[at * BLOCK : (at + 1) * BLOCK]

    blocks = [
        at
        for at in range(system.blocks)
        if any(block(memory, at) != block(memories[0], at) for memory in memories)
    ]
    contents, picks = {}, []
    for memory in memories:
        for at in blocks:
            picks.append(contents.setdefault(block(memory, at), len(contents)))
    if len(contents) > 0xFFFF:
        raise ValueError("the blocks have more than 65535 different contents")
    # An even number of 16 bits, so that the shader's struct is the file's size
    room = system.blocks + system.blocks % 2
    unused = [0] * (room - len(blocks))
    return {
        **others,
        "blocks.bin": struct.pack(f"<2I{room}H", len(frames), len(blocks), *blocks, *unused),
        "contents.bin": b"".join(contents),
        "picks.bin": struct.pack(f"<{len(picks)}H", *picks),
    }


def import_animation(scene, dumps, root):
    for directory, *_ in import_scene.SYSTEMS.values():
        assets = root / directory / scene / "assets"
        if (assets / "info.txt").is_file():
            break
    else:
        raise ValueError(f"no scene {scene}")
    scene_info = dict(import_scene.read_info(assets / "info.txt"))
    console = scene_info.get("console")
    if console not in SYSTEMS:
        raise ValueError(f"{scene} is a {console} scene, which this doesn't animate")
    out = assets / "animation"
    if out.exists():
        raise ValueError(f"{out} exists: delete it to import the animation again")
    first = int(scene_info["frame"])
    numbers = sorted(int(path.name) for path in dumps.iterdir() if path.name.isdigit())
    if len(numbers) < 2 or numbers != list(range(first, first + len(numbers))):
        raise ValueError(f"{dumps} doesn't hold frame {first} and the ones after it, without a gap")
    for number in numbers:
        keys = read_frame(dumps / str(number), number, console)[2]
        for key in ("pin", "width", "height"):
            if keys.get(key) != scene_info[key]:
                raise ValueError(f"{dumps / str(number)}: its {key} isn't the scene's")
        if Path(keys.get("recording", "")).name != scene_info["recording"]:
            raise ValueError(f"{dumps / str(number)}: not from the scene's recording")
    names = read_frame(dumps / str(first), first, console)[0]
    if any((assets / name).read_bytes() != (dumps / str(first) / name).read_bytes() for name in names):
        raise ValueError(f"{dumps / str(first)} isn't the scene's dump")

    with ProcessPoolExecutor() as workers:
        drawn = list(workers.map(drawn_frame, [(dumps, number, first, console) for number in numbers]))
    files = pack(SYSTEMS[console], [files for files, _ in drawn])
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
