#!/usr/bin/env python3
"""Checks check-scene.py's SNES redraw against Snes9x on generated ROMs, run by hand.

    tools/dump/check-scene-roms.py GTH GTH_DATA WORK_DIR COUNT [--seed SEED]

GTH is the game harness's gth, and GTH_DATA a harness data directory with the snes9x core fetched
(tools/dump/README.md, "Checking `gth dump`", says how to get both). Makes COUNT ROMs, one for each
seed from SEED (default 0) on. A ROM fills VRAM, CGRAM and the sprite table with random bytes, sets
random registers and then loops, so every line is drawn with the same ones. The seed picks the
mode in turn: 0, 1, 1 with BG3's priority tiles in front, 3 and 7. The registers are the tile
maps, tile sizes and scrolls, or Mode 7's matrix, centre, scroll, flips and what's outside its map,
then the mosaic, sprites, windows, both screens, colour math and brightness.

`gth dump --rom` runs each ROM on the core and dumps a frame, and the core's picture must match
check-scene.py's redraw of the dump. Prints the seeds that don't: COUNT 1 with --seed makes one
again. WORK_DIR (made if missing) holds one ROM and its dump at a time, deleted once compared.

It's for a change to the redraw of something that no scene uses. It holds and reads no game's data.
Exit status: 0 every ROM matches, 1 some differ, 2 usage, or a ROM couldn't be dumped or compared.
"""

import argparse
import importlib.util
import random
import shutil
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True

spec = importlib.util.spec_from_file_location("check_scene", Path(__file__).with_name("check-scene.py"))
check_scene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_scene)

MODES = (0x00, 0x01, 0x09, 0x03, 0x07)  # BGMODE's low 4 bits, by seed: 9 is mode 1 with BG3 in front
FRAMES = 12  # The setup takes a few frames, in forced blank

# Where the memories are in the ROM (LoROM: each bank's 32 KB at $8000): the code is at its start
CGRAM_AT, OAM_AT, VRAM_AT, ROM_SIZE = 0x4000, 0x4200, 0x8000, 0x20000


class Code:
    """65816 code that writes registers, one after the other."""

    def __init__(self):
        self.bytes = bytearray((0x78, 0x18, 0xFB, 0xE2, 0x30))  # sei, clc, xce, sep #$30

    def write(self, register, *values):
        """Writes each value's low byte to the register."""
        for value in values:
            self.bytes += bytes((0xA9, value & 0xFF, 0x8D, register & 0xFF, register >> 8))  # lda #, sta

    def write_word(self, register, value):
        """Both bytes of a register that is written twice, low byte first."""
        self.write(register, value, value >> 8)

    def copy(self, mode, register, address, size):
        """DMA from a 24-bit address to $2100 + register."""
        self.write(0x4300, mode)
        self.write(0x4301, register)
        for i, value in enumerate((address, address >> 8, address >> 16, size, size >> 8)):
            self.write(0x4302 + i, value)
        self.write(0x420B, 1)


def mode7_registers(source, code):
    code.write(0x211A, source.randrange(256))  # M7SEL
    # Unscaled, turned and scaled a little or more, or any matrix
    scale = source.choice((0, 0x180, 0x400, 0x8000))
    for i in range(4):
        identity = 0 if i in (1, 2) else 0x100
        code.write_word(0x211B + i, source.randrange(-scale, scale) if scale else identity)
    for register in (0x211F, 0x2120):  # M7X and M7Y: the PPU ignores the top 3 bits
        code.write_word(register, source.randrange(0x10000))
    near = source.random() < 0.5
    for register in (0x210D, 0x210E):  # M7HOFS and M7VOFS
        code.write_word(register, source.randrange(-300, 1100) if near else source.randrange(0x10000))


def tile_mode_registers(source, code):
    for register in range(0x2107, 0x210D):  # BG1SC to BG4SC, BG12NBA, BG34NBA
        code.write(register, source.randrange(256))
    for register in range(0x210D, 0x2115):  # BG1HOFS to BG4VOFS
        code.write_word(register, source.randrange(0x400))


def make_rom(seed):
    """A 128 KB ROM, and the mode it draws in."""
    source, code = random.Random(seed), Code()
    mode = MODES[seed % len(MODES)]
    if mode == 7:  # The high bytes are the pixels: a third are transparent
        vram = bytearray(source.randbytes(65536))
        for at in range(1, 65536, 2):
            if source.random() < 1 / 3:
                vram[at] = 0
    else:  # Clearing half of the bit planes' words makes 1 pixel in 4 or so transparent
        vram = b"".join(source.randbytes(2) if source.random() < 0.5 else bytes(2) for _ in range(0x8000))

    code.write(0x2100, 0x8F)  # Forced blank
    code.write(0x4200, 0)  # No interrupts
    code.write(0x420C, 0)  # No HDMA
    code.write(0x2115, 0x80)
    code.write_word(0x2116, 0)
    code.copy(1, 0x18, 0x018000, 0x8000)
    code.copy(1, 0x18, 0x028000, 0x8000)
    code.write(0x2121, 0)
    code.copy(0, 0x22, 0x8000 + CGRAM_AT, 512)
    code.write_word(0x2102, 0)
    code.copy(0, 0x04, 0x8000 + OAM_AT, 544)
    code.write_word(0x2102, 0)

    code.write(0x2101, source.randrange(256))  # OBSEL
    code.write(0x2105, mode | source.randrange(16) << 4)
    code.write(0x2106, source.randrange(256) if source.random() < 0.5 else 0)  # MOSAIC
    (mode7_registers if mode == 7 else tile_mode_registers)(source, code)
    windows = source.random() < 0.5
    for register in (0x2123, 0x2124, 0x2125):  # W12SEL, W34SEL, WOBJSEL
        code.write(register, source.randrange(256) if windows else 0)
    for register in range(0x2126, 0x212C):  # WH0 to WH3, WBGLOG, WOBJLOG
        code.write(register, source.randrange(256))
    for register in (0x212C, 0x212D, 0x212E, 0x212F):  # TM, TS, TMW, TSW
        code.write(register, source.randrange(32))
    code.write(0x2130, source.randrange(256) & 0xF2)  # CGWSEL, without direct colour
    code.write(0x2131, source.randrange(256))  # CGADSUB
    for channel in (0x20, 0x40, 0x80):
        code.write(0x2132, channel | source.randrange(32))  # COLDATA
    code.write(0x2133, 0)  # SETINI
    code.write(0x2100, source.choice((15, source.randrange(1, 16))))
    code.bytes += bytes((0x80, 0xFE))  # bra to itself
    assert len(code.bytes) <= CGRAM_AT

    rom = bytearray(ROM_SIZE)
    rom[: len(code.bytes)] = code.bytes
    rom[CGRAM_AT : CGRAM_AT + 512] = source.randbytes(512)
    rom[OAM_AT : OAM_AT + 544] = source.randbytes(544)
    rom[VRAM_AT : VRAM_AT + 65536] = vram
    # The header: the title, LoROM, no extra hardware, 128 KB, no RAM, North America
    rom[0x7FC0:0x7FDC] = b"CHECK-SCENE ROM".ljust(21) + bytes((0x20, 0, 7, 0, 1, 0, 0))
    struct.pack_into("<2H", rom, 0x7FDC, 0xFFFF, 0)
    struct.pack_into("<H", rom, 0x7FFC, 0x8000)  # The reset vector
    checksum = sum(rom) & 0xFFFF
    struct.pack_into("<2H", rom, 0x7FDC, checksum ^ 0xFFFF, checksum)
    return bytes(rom), mode


def compare(gth, data, work, seed):
    """The number of pixels that differ, and the mode. ValueError if the ROM can't be dumped."""
    contents, mode = make_rom(seed)
    rom, dump = work / f"rom-{seed}.sfc", work / f"dump-{seed}"
    if dump.exists():
        raise ValueError(f"{dump} exists already")
    try:
        rom.write_bytes(contents)
        command = [gth, "dump", data, "--rom", rom, "--core", "snes9x"]
        command += ["--frames", str(FRAMES), "--out", dump]
        ran = subprocess.run(command, capture_output=True, text=True, check=False)
        if ran.returncode:
            raise ValueError(f"gth dump failed: {ran.stderr.strip()[-500:]}")
        # Every line must have been drawn in the ROM's mode, or the comparison says nothing about it
        rows = list(struct.iter_unpack("<45H", (dump / "registers.bin").read_bytes()))
        if any(row[0] & 0x80 or row[3] & 15 != mode for row in rows):
            raise ValueError("the dump isn't of the ROM's picture")
        return len(check_scene.differences(dump)), mode
    finally:
        rom.unlink(missing_ok=True)
        shutil.rmtree(dump, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("gth", metavar="GTH")
    parser.add_argument("data", metavar="GTH_DATA")
    parser.add_argument("work", type=Path, metavar="WORK_DIR")
    parser.add_argument("count", type=int, metavar="COUNT")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.count < 1 or args.seed < 0:
        parser.error("COUNT must be 1 or more, and SEED 0 or more")
    args.work.mkdir(parents=True, exist_ok=True)

    drawn, differing = Counter(), 0
    for seed in range(args.seed, args.seed + args.count):
        try:
            pixels, mode = compare(args.gth, args.data, args.work, seed)
        except Exception as error:  # Whatever it is, it mustn't exit with 1, as a difference does
            print(f"check-scene-roms.py: seed {seed}: {type(error).__name__}: {error}", file=sys.stderr)
            return 2
        drawn[mode] += 1
        if pixels:
            differing += 1
            print(f"seed {seed}: BGMODE {mode}, {pixels} different pixels", flush=True)
    modes = ", ".join(f"{count} with BGMODE {mode}" for mode, count in sorted(drawn.items()))
    print(f"{args.count} ROMs ({modes}): {differing} differ")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
