# Dump tools

These tools take the memory dumps and reference screenshots that the tests render from. Each one
dumps a single frame: the video memory, the registers that the frame's lines were drawn with, and
the emulator's own picture of that frame.

| System | Tool |
| --- | --- |
| Genesis cartridges | the game harness's `gth dump` (below) |
| PC Engine HuCards | `gth dump` (below) |
| Sega CD | `gth dump` (below); or `genesis-savestate.rkt` and `gpgx-frame/gpgx-dump.sh` ([genesis.md](genesis.md)), from a savestate |
| SNES cartridges | `gth dump` (below) |
| PC Engine CD | `gth dump` (below); or `mesen-dump.lua`, a [Mesen 2](https://www.mesen.ca) script (below), for a frame to compare |
| NES | `gth dump`, once ppu renders NES frames (plan V5) |

## `gth dump` (Genesis, Sega CD, PC Engine and SNES)

[game-transformer-harness](https://github.com/zoey-youssef/game-transformer-harness) runs
libretro cores at pinned builds of its own forks, records play, and replays a recording
deterministically. Its `gth dump` command replays a recording to a frame (or runs a ROM from
power-on, for test ROMs) and writes the frame's video memory and registers, with
`screenshot.png` (the core's own frame) and `info.txt`. Its [docs/dump.md][gth-dump] is the
interface and defines the formats: the command line, every key of `info.txt`, and every file of
a [Genesis][gth-genesis], a [Sega CD][gth-segacd], a [PC Engine][gth-pce] and a [Super Nintendo][gth-snes] dump. `info.txt`'s `formatVersion` goes up when a
format changes; ppu reads versions 1 and 2. In short:

- Our core forks log what changes while the picture is drawn, so their dumps are `perLine=yes`
  (version 2, the harness's ["Mid-frame changes"][gth-lines]). The memory files hold the memory as
  the display started, `*-writes.bin` lists every later write that changed it, `line-writes.bin`
  says how many of those writes each line was drawn with, and the register rows hold each line's
  registers (on Genesis in `line-registers.bin`; `registers.bin` is line 0's). A raster split, or
  Truxton's animation tiles uploaded while the picture is drawn, are then in the dump.
- A `perLine=no` dump (version 1, or a core without the log) holds only the frame's end, so a frame
  that changes memory or registers while it is drawn doesn't match its screenshot. `--scan` doesn't
  flag these frames, but `check-scene.py` finds them ("Importing a scene" below).
- PC Engine `registers.bin` has a row per screenshot row. `gth dump` sets pce_fast's framing to
  Mesen's (242 rows from VDC line 14), so rows line up with Mesen dumps.
- A PC Engine CD game's dump has `console=PC Engine CD` and is otherwise a PC Engine one, with the same
  files: the disc adds RAM and sound, not video hardware. `check-scene.py`, `import-scene.py` and
  `import-animation.py` take it as one.
- A Sega CD game's dump has `console=Sega CD` and is otherwise a Genesis one, with two more files:
  `wordram.bin` and `asic.bin`, the memory and registers of the CD unit's graphics chip. What that chip
  draws is in VRAM by the time it's shown, so the picture needs neither. `import-scene.py` leaves them
  out, as word RAM can hold parts of the disc or the BIOS.
- SNES dumps come from Snes9x, which draws each line at dot 128 and rounds colour math its own way
  (the harness's ["Super Nintendo"][gth-snes]): a renderer that follows the PPU can be a level of
  31 off its screenshot in fades and halved subtractions. Its screenshot is 512 wide when a line of
  the frame is in high resolution.
- `--scan` writes per-frame counters (sprites, H40, hscroll mode, window, raster interrupt) to
  pick frames from a recording.

The Genesis and PC Engine renderers draw a scene's own frame from its memory files and register rows
only, so what it writes to memory while it is drawn must not show in its picture (best if its
`*-writes.bin` files are empty). The frames after it, in a Genesis or Sega CD scene's animation, may
write VRAM. SNES scenes may have colour writes, which the SNES renderer replays line by line, as
`dkc_jungle`'s HDMA colour gradient needs, but no VRAM or OAM writes yet
([snes/README.md](../../snes/README.md)).

`import-animation.py` makes a scene's animation from dumps of its frame and the ones after it. What
it takes depends on the system:

- Genesis and Sega CD: from `perLine=yes` dumps it holds the memory as each picture started and the
  VRAM written while it was drawn (`vram-writes.bin`). It refuses writes to the sprite table, colours
  or vertical scrolls while it was drawn, and a line whose registers aren't those of `registers.bin`,
  but for the ones that only run DMA. It takes `perLine=no` dumps too, which hold the memory as each
  frame ended.
- PC Engine and PC Engine CD: it holds each line's registers, but one memory a frame. It takes
  `perLine=no` dumps, and `perLine=yes` ones only when what was written while the picture was drawn
  doesn't show in it: it redraws the picture without those writes, and refuses the dump if it differs.
- SNES: `perLine=yes` dumps only. It holds each line's registers and the colours written while the
  picture was drawn (`cgram-writes.bin`), and refuses VRAM and OAM writes while it was drawn, as
  well as high-resolution frames and the registers that `check-scene.py` refuses.

`tools/dump/test/harness-check.sh` checks it in CI ("Checking `gth dump`" below).

[gth-dump]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md
[gth-genesis]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md#genesis
[gth-segacd]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md#sega-cd
[gth-pce]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md#pc-engine
[gth-lines]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md#mid-frame-changes
[gth-snes]: https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md#super-nintendo

### Importing a scene

A scene is one frame of a game for a renderer to match: its video memory and registers, and the
emulator's picture of it.

1. Pick a frame. `--scan` gives each frame's counters as CSV. On Genesis, prefer frames whose
   `hint` is 0: a frame that changes registers mid-frame redraws in step 3, but the Genesis
   renderer draws one set of registers for the whole frame.

   ```sh
   gth dump DATA_DIR RECORDING --scan --out scan.csv
   ```
2. Dump it, outside this repository, and look at `screenshot.png`:

   ```sh
   gth dump DATA_DIR RECORDING --frame F --out DUMP_DIR
   ```
3. Check that the dump's memory reproduces its own screenshot:

   ```sh
   tools/dump/check-scene.py DUMP_DIR
   ```

   It redraws the frame, line by line from a `perLine=yes` dump's rows and writes, and must
   report 0 different pixels (exit 0). Otherwise pick another frame:
   - Exit 1, some pixels differ: the memory isn't what the picture was drawn with (in a
     `perLine=no` dump, the game changed something while the picture was drawn), so no renderer
     could match it.
   - Exit 2, the dump can't be checked: its registers turn on a feature the check doesn't draw,
     which the message names (interlace, say), or a file is unreadable.

   On SNES it draws backgrounds in modes 0, 1, 3 and 7, sprites, the windows and colour math, as
   Snes9x does, and compares pixels at the PPU's 5 bits a channel (Snes9x keeps a sixth bit of
   green through colour math). It refuses modes 2, 4, 5 and 6, high resolution, interlace, 239
   lines, Mode 7's EXTBG and direct colour, but draws forced-blank rows black whatever they hold.
   Every 37th frame of a Donkey Kong Country recording (126 frames) redraws exactly, but for 10
   high-resolution ones, which it refuses. The pictures that Snes9x drew from 1000 generated ROMs,
   200 in each of modes 0, 1, 1 with BG3 in front, 3 and 7, all redraw exactly too
   ([below](#checking-the-snes-redraw-against-snes9x)). Made-up frames test the backgrounds, 16 x
   16 tiles, Mode 7, sprites and priority rotation, windows, and Snes9x's colour math (dimming,
   clipping, halving, sprite palettes 0-3), and the 34-tile limit with sprites at X -256, worked
   out from Snes9x's source. Mosaic outside Mode 7, the 32-sprite limit, adding the sub screen and
   clipping to black have no test of their own: only the recording's frames and the ROMs cover
   them. Nothing in CI compares them with Snes9x: the scenes use none of them (their lines have at
   most 22 sprites and 27 tiles).
4. Import it under a scene id, `<game>_<scene>` in lower-case letters, digits and underscores:

   ```sh
   tools/dump/import-scene.py DUMP_DIR truxton_fortress
   ```

   This writes `genesis/truxton_fortress/assets/` (`segacd/` for the Sega CD, `pce/` for the PC Engine,
   `pcecd/` for the PC Engine CD, `snes/` for the SNES: the memory files, a `perLine=yes` dump's
   per-line files, and `info.txt`) and `tests/reference/truxton_fortress.png`. `info.txt` keeps the
   recording's file name and frame, and drops its path.
5. Commit both. The system's `games.mk` lists a scene only once its renderer can draw it.

Both scripts need only Python 3. `import-scene.py` doesn't run the check itself. It writes
nothing and exits with 1 when the dump's `formatVersion` isn't 1 or 2, or is missing (dump the frame
again with the harness CI pins), when it has warnings, isn't from a recording or a pinned core, or
has a missing, unknown or wrongly sized file, and when the scene exists already (delete it first
to import it again). `make test-tools` runs their tests
(`test/check-scene-test.py`, `test/import-scene-test.py`); the first also redraws every committed
scene from its assets and reference, which must match exactly.

### Checking the SNES redraw against Snes9x

```sh
tools/dump/check-scene-roms.py GTH GTH_DATA WORK_DIR COUNT [--seed SEED]
```

The scenes use little of what `check-scene.py` draws on SNES, and the renderer's tests compare with
it, so a mistake in it is one in the renderer too. This makes COUNT ROMs with random memory and
registers, runs each on the harness's Snes9x (`gth dump --rom`) and compares the picture with the
redraw of its dump. The ROMs take modes 0, 1, 1 with BG3 in front, 3 and 7 in turn, with random maps,
scrolls, Mode 7 matrices, flips and what's outside the map, mosaic, sprites, windows, screens, colour
math and brightness. It exits with 1 and names the seeds if any pixel differs, and keeps one ROM and
dump on disk at a time. Run it by hand after a change to the SNES redraw; CI doesn't.

Seeds 0 to 999 all redraw exactly, on Snes9x f0e2f0d, which the harness at the commit CI pins runs.
It needs that Snes9x or a newer one: the one that harnesses before f0d674e pin (a41e315) mirrored a
flipped Mode 7 line in pieces where a window split it, or with a mosaic size that doesn't divide 256,
so a few ROMs differ there. The scenes' dumps are from the older one, which draws them the same, as
they flip nothing. A ROM sets its registers once, so this says nothing of registers that change from
line to line, which the scenes do.

[Checking `gth dump`](#checking-gth-dump) says how to get GTH and GTH_DATA.

### Checking `gth dump`

```sh
GTH=/path/to/gth GTH_DATA=/path/to/data tools/dump/test/harness-check.sh [work-dir]
```

It builds the Genesis test ROM (`test/genesis-test-rom.rkt`, plain and `--animated`), the PC
Engine one and the SNES one (`test/pce-test.s` and `test/snes-test.s`, as in "Checking the
script" below), dumps them with `gth dump --rom` and checks the dumps with `test/check.py
gth-genesis`, `gth-pce` and `gth-snes`:

- `info.txt`: the format version, the console, the core, a pinned build (`pin`), `perLine=yes`, no
  warnings, the write counts, and for the PC Engine the framing options, `firstLine=14`, 242 rows of
  32 bytes.
- Genesis: every byte of VRAM, CRAM, VSRAM and the 24 registers against the ROM's patterns (the
  animated ROM's CRAM entry 1 aside), no writes while the picture is drawn, every line's registers
  and scrolls, and a 320x224 screenshot in CRAM's colours only (Genesis Plus GX's 5- and 6-bit
  widening), at least 16 of them. The animated ROM's CRAM must differ between frames 30 and 31.
- PC Engine: the memory at the display's start (the vertical blank's VRAM, colour and SAT writes,
  all from this frame's counter, and the raster handler's VRAM word still the last frame's), the
  raster handler's VRAM and palette writes on line 100 (only those that change a value), every
  register row and the writes each was drawn with, blank rows outside the display, and the
  screenshot's edges against each row's scroll. pce_fast applies the handler's `BYR` at line 100
  only when its write beats the line's render point, which varies with the frame (Mesen always
  does), and draws line 101 from `Y = 1` (Mesen: 2); the rows say which. The script checks frames
  10 to 18 for this.
- SNES, frames 10, 11 and 60 through Snes9x: everything `check.py snes` checks of Mesen's dump
  ("Checking the script"), with one difference, and the per-line files: no VRAM or OAM writes
  while the picture is drawn, and each row drawn with the HDMA colour writes up to its line. The
  difference is row 111: Snes9x draws a line all at once, at dot 128, and the V-IRQ handler writes
  `TM` and `COLDATA` before that on line 112, so they show from row 111 on, where Mesen's dump has
  them from row 112 (the harness's ["Super Nintendo"][gth-snes]; its `tests/test_snes_core.py`
  pins the same two values). Frame 1, in forced blank throughout, must be `perLine=no`.
- That a screenshot from another frame fails the checks, and a missing or other format version
  fails.
- `check-scene.py` (above): it redraws the Genesis frames and the PC Engine ROM's raster split
  exactly, reports a screenshot from another frame, and refuses the PC Engine ROM's grayscale.

GTH_DATA is a harness data directory with the cores fetched. From a checkout of
[game-transformer-harness](https://github.com/zoey-youssef/game-transformer-harness) at the
commit CI pins (`HARNESS_SHA` in `.github/workflows/test.yml`), with rustup, uv and Racket:

```sh
uv sync --locked && uv run --locked maturin develop --uv --locked
.venv/bin/gth cores fetch data   # or, for the three cores the check runs only:
# .venv/bin/python -I /path/to/ppu/tools/dump/test/gth-fetch-cores.py data genesis_plus_gx mednafen_pce_fast snes9x
GTH=$PWD/.venv/bin/gth GTH_DATA=$PWD/data /path/to/ppu/tools/dump/test/harness-check.sh
```

CI runs it on every commit in each commit's `harness dump check` job, beside its `test` job, on
Ubuntu 24.04 with cc65 from apt; the commit's `test` status needs both. It fetches only the
cores it runs, with `test/gth-fetch-cores.py`: `gth cores fetch` loads every core in the lock,
and the harness builds them on `ubuntu-latest`, so a core rebuilt on a newer Ubuntu (fbneo, on
26.04) doesn't load on 24.04. A commit without the check (from before it) shows its job green
with a notice that it was skipped. To move CI to a newer
harness, change `HARNESS_SHA` (and the uv version, if the harness's changed) and the commit in the
links to the harness's docs, which `harness-check.sh` compares with it. If the harness
raised `formatVersion`, the check fails until `GTH_FORMAT_VERSION` in `test/check.py` follows, and
`FORMAT_VERSIONS` in `import-scene.py` (which `tools/animation/import-animation.py` uses too) with
it: first check what changed against everything
here that reads a dump.

## Games, BIOS files and licensing

ROMs, disc images, BIOS files and savestates are never committed, and never uploaded to CI (as
inputs, caches or artifacts): they stay in a folder of their own outside the repo. CI tests the
tools on test ROMs written for them (`test/`) and on made-up files. What a game's scene commits
is what the dump tools write from them: the frame's video memory, its registers and the
emulator's screenshot. An animated scene ([Genesis and Sega CD](../../genesis/README.md#animation),
[PC Engine and PC Engine CD](../../pce/README.md#animation), [SNES](../../snes/README.md#animation))
also commits the video memory, colours and sprites that change in the frames after it, and their
registers or scrolls. Emulator cores are built or downloaded from their own projects, pinned (Mesen by
its release's checksum, Genesis Plus GX by its commit, the harness's cores by the SHA-256 in its
`cores.lock`), and only
run, never copied in.

Keep that folder in one subfolder per system, with BIOS files apart:

| Folder | Holds |
| --- | --- |
| `snes/`, `pce/`, `genesis/` | cartridge ROMs, one file per game |
| `pcecd/<game>/`, `segacd/<game>/` | one disc per folder: its `.cue` and every file the cue names, beside it under the names it gives |
| `bios/` | the PC Engine System Card 3.0 (256 KB, see below) and the Sega CD BIOS for each disc region |

## Mesen 2 (SNES, PC Engine and PC Engine CD frames for comparison)

`mesen-dump.lua` works out the console from the loaded ROM. It needs Mesen 2.1 or later; it was
written against 2.1.1. It must be allowed to write files: in the script window, turn on
Script → Settings → "Allow access to I/O and OS functions", or pass
`--debug.scriptWindow.allowIoOsAccess=true` on the command line.

### Headless

```sh
MESEN=/path/to/Mesen [PPU_DUMP_BIOS=<system card>] tools/dump/mesen-dump.sh \
  <rom or .cue> <out-dir> [frame] [savestate.mss]
```

On macOS `MESEN` is `Mesen.app/Contents/MacOS/Mesen`; on Linux it is the `Mesen` file from the
Linux x64 release, which also needs SDL2 (`libsdl2-2.0-0` on Ubuntu). The wrapper runs Mesen with
`--testrunner`, which emulates as fast as it can without a window (and without a display on
Linux). It gives Mesen a home folder of its own, with an empty `settings.json` (Mesen's defaults),
so your Mesen settings neither change the dump nor get changed by it. Without that file Mesen
opens its setup wizard instead of running. What that covers:

- Linux: Mesen's folder is `$XDG_CONFIG_HOME/Mesen2`, and the wrapper points `XDG_CONFIG_HOME`
  into its own `HOME`. CI runs this case.
- macOS: Mesen's folder is `~/Library/Application Support/Mesen2`, where macOS takes `~` from
  `CFFIXED_USER_HOME`, not `HOME`, so the wrapper sets both. This case is untested: dumps on macOS
  so far used a portable Mesen.
- A portable Mesen (one with a `settings.json` next to the executable, on either system) uses its
  own folder instead, so its settings do apply to the dump; the test runner doesn't save them.

The wrapper then checks the exit code and the file sizes, and prints any warnings from
`info.txt`.

- `frame` is which frame to dump, counted from 1 at the first frame that starts after the script
  (or the savestate) loads. It defaults to 1.
- `savestate.mss` is loaded first. Save one in Mesen at the screen you want (File → Save State
  saves under Mesen's `SaveStates` folder), and the dump then starts from there.
- `PPU_DUMP_BIOS` is the System Card for a PC Engine CD game (below). It is required for a `.cue`
  and refused for anything else.

#### PC Engine CD

A PC Engine CD game is given as its `.cue`. Mesen 2.1.1 reads the files the cue names from the
cue's own folder (a name with a folder in it is taken relative to that folder), and accepts data
tracks in `MODE1/2352` or `MODE1/2048` and `AUDIO` tracks, which is how disc images are usually
kept (`.bin` tracks). The dump's `console` is `PC Engine`, and its files are the PC Engine ones.

Mesen loads the System Card from its home folder's `Firmware` folder, as
`[BIOS] Super CD-ROM System (Japan) (v3.0).pce` or `syscard3.pce`, and checks only that it is
262144 bytes. Version 3.0 runs every CD-ROM², Super CD-ROM² and Arcade CD-ROM² game; Games
Express discs need a different card, which the wrapper doesn't provide. Mesen has no setting for
the Firmware folder, and the wrapper's own home folder starts empty, so the wrapper copies
`PPU_DUMP_BIOS` there as `Firmware/syscard3.pce` (in both of the home folders below). Before
starting Mesen it exits with 2 and says why if:

- the `.cue` has no `PPU_DUMP_BIOS`, or `PPU_DUMP_BIOS` isn't a 262144-byte file (without a card,
  Mesen fails to load the game, and its window would ask for one with a dialog);
- the `.cue` names no file, or a file that isn't in its folder;
- `PPU_DUMP_BIOS` is set for a cartridge, which doesn't use it.

A portable Mesen (below) loads the card from its own `Firmware` folder instead: the wrapper says
so, and the card must then be in that folder. `PPU_DUMP_BIOS` is still required for a `.cue`
then, on purpose: every CD dump names its card explicitly, whichever Mesen runs it.

Under the hood, the wrapper runs:

```sh
HOME=<dir> CFFIXED_USER_HOME=<dir> XDG_CONFIG_HOME=<dir>/.config \
  DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 \
  PPU_DUMP_OUT=<out-dir> PPU_DUMP_FRAME=<frame> PPU_DUMP_STATE=<state> \
  Mesen --testrunner --debug.scriptWindow.allowIoOsAccess=true \
  --debug.scriptWindow.scriptTimeout=5 \
  --snes.disableFrameSkipping=true --pcEngine.disableFrameSkipping=true \
  tools/dump/mesen-dump.lua <rom> --timeout=<seconds>
```

`<dir>/.config/Mesen2/settings.json` and `<dir>/Library/Application Support/Mesen2/settings.json`
hold `{}`, and for a `.cue` each of those folders gets `Firmware/syscard3.pce`, a copy of
`PPU_DUMP_BIOS`. `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT` stops
.NET from loading ICU: on Linux that brings in the system's libstdc++ ahead of the copy built into
Mesen's core, which then aborts with `std::bad_cast` as it loads (Mesen 2.1.1 on Ubuntu 24.04).

With `PPU_DUMP_OUT` set, the script stops Mesen when it is done. Mesen exits with 0 on success
and 1 when the dump fails, and the reason goes to stderr. A timeout, or a script that doesn't
load, gives -1 (255).

### From the script window (untested)

This mode hasn't been tried yet. Until it has, dump headless: save a state at the screen you
want in Mesen, then pass it to the wrapper as `savestate.mss`.

Load the game and get to the screen you want, then open Debug → Script Window, open
`mesen-dump.lua` and run it. It dumps the next frame that starts into the script's data folder,
which is `LuaScriptData/mesen-dump` in Mesen's home folder. It reports the folder in the script
log and on screen, and leaves the game running. `PPU_DUMP_FRAME` and `PPU_DUMP_STATE` also apply
here when they are set in Mesen's environment, but normally you'd leave both unset.

The headless wrapper avoids some hazards that you have to avoid yourself here:

- Don't fast-forward or turn on run-ahead. Mesen then skips rendering some frames, and the
  screenshot can be an older frame than the registers and memory.
- Don't set breakpoints. They stop the script's line-by-line stepping, and the dump fails with
  "stepping lost its place".
- Raise Script → Settings → script timeout (1 second by default) if the dump stops with a
  timeout: the end of the dumped frame reads and compares all the memory and encodes the PNG in
  Lua.

### Output files

Every multi-byte value is little-endian. Memory is dumped as it was at the start of the frame's
first displayed line (on SNES, the first line out of forced blank), so it includes whatever the
game uploads during vertical blank or forced blank. If it changes later in the displayed lines
(up to the start of vertical blank, so the game's uploads for the next frame don't count),
`info.txt` gets a warning. On SNES that includes uploads in forced blank after the last displayed
line: those lines are already drawn, so the dump is right, but the warning still appears. If no
line is displayed, memory is dumped as of the frame's end, also
with a warning. The register rows show the state each line was drawn with.

Palette memory is the exception to the warning: its writes from that first displayed line to the
end of the display are logged in a palette writes file (`cgram-writes.bin` or
`palette-writes.bin`), so a renderer can rebuild the palette at any point of the frame, as for an
HDMA gradient or a raster palette swap. The palette file itself keeps the frame-start state. At
the end of the display the script checks that the frame-start palette plus the logged writes is
the palette in memory, and warns if it isn't (a write the log missed).

The palette writes file is binary: one 8-byte row per colour write, four `uint16` fields, in the
order the writes happened:

| # | Field | Value |
| --- | --- | --- |
| 0 | line | the scanline the write happened on, in Mesen's numbering (the register rows' numbering below: SNES row *i* is scanline *i* + 1, PC Engine row *i* is scanline *i* + 14) |
| 1 | dot | the horizontal position of the write, per console below |
| 2 | index | the colour written (0-255 on SNES, 0-511 on PC Engine) |
| 3 | value | the colour's whole value after the write, in the palette file's format |

It is binary for the same reason as `registers.bin`: a renderer loads it as a buffer as is (an
array of `uvec2`, or of four `uint16`), with no parsing, and replays it per line. Its length is
`paletteWrites` × 8 bytes; a frame without palette writes gives an empty file.

`info.txt` has one `key=value` per line: `console` (`SNES` or `PC Engine`), `frame` (Mesen's
frame counter), `width` and `height` (the screenshot's size), `rows` and `rowBytes` (the size of
`registers.bin`), `paletteWrites` (the number of rows in the palette writes file), and one
`warning=` line per warning.

#### SNES

The files are the ones `gth dump` writes, in the same layout, and a palette writes file. The
harness's [docs/dump.md][gth-snes] defines them: `vram.bin`, `cgram.bin`, `oam.bin`, the 45 fields
of a `registers.bin` row and `screenshot.png`. What differs here:

- `cgram-writes.bin` has 8 bytes per row: every CGRAM write during the display (see above), the
  ones that changed nothing too. Its `dot` is the PPU's H counter, and its `index` can be a guess
  (below).
- There is no `vram-writes.bin`, `oam-writes.bin` or `line-writes.bin`: a warning counts the
  VRAM and OAM bytes that changed, and `info.txt` has no `field`, `vramWrites` or `oamWrites`.
- `registers.bin` has 224 rows for scanlines 1 to 224, or 239 (1 to 239) when SETINI's overscan
  bit is set at the frame's start, and the screenshot is 256 pixels wide and as high: high
  resolution and interlace aren't supported (below).
- Each row is sampled at dot 23 of its line, which is where Mesen draws the line's first pixel, so
  the row holds every write that reaches the start of the line. A write later in the line, such as
  an IRQ handler's, shows from the next row on, even though Mesen's picture changes partway along
  the line. Snes9x draws a line all at once at dot 128 instead, so a write between those dots is a
  row earlier in its dumps (the harness's "Super Nintendo" lists this and its other differences,
  and "Checking `gth dump`" above the one the test ROM shows). HDMA runs in the H-blank before a
  line, so it lands on the same row in both.
- `WBGLOG`, `WOBJLOG` and `CGWSEL` bits 4-7 come from the last write the script saw ("Gaps and
  limits").

In `cgram-writes.bin`, a row is logged when the game (CPU, DMA or HDMA) writes a colour's high
byte to $2122, which stores both bytes; the script watches $2122 because Mesen 2.1.1 doesn't call
scripts back on writes to CGRAM itself. `dot` is the PPU's H counter (0-339, as $213C reads it). Mesen draws pixel *x*
of a line at dot *x* + 22 and looks colours up as it draws, so a write at dot *d* shows from pixel
*d* − 21 on, and a write from dot 277 on (in H-blank, where HDMA writes) from the next line on. While the screen is drawn,
Mesen writes a CPU's CGRAM write to the colour the PPU is reading at that moment, not to CGADD's,
as the hardware does. The script can only read that address as of the PPU's last catch-up, which
Mesen does when it handles the write, after the script's callback: such a row's `index` is a guess
and may be wrong, and `info.txt` warns with the number of these rows. Writes in forced blank or in
the H-blank window Mesen allows (H counter below 22 or from 274 on), which is where HDMA and
well-behaved games write, have the right index.

#### PC Engine

The files are the ones `gth dump` writes, in the same layout, and a palette writes file. The
harness's [docs/dump.md][gth-pce] defines them: `vram.bin`, `palette.bin`, `sat.bin`, the 16
fields of a `registers.bin` row and `screenshot.png`. What differs here:

- `palette-writes.bin` has 8 bytes per row: the VCE palette writes during the display (see above).
- `registers.bin` always has 242 rows, one for each of Mesen's output lines (VDC scanlines 14 to
  255), and `screenshot.png` is width × 242.
- Each row holds its own line's values, sampled at the end of the line. Writes the game makes
  during a line show in the register fields (0-9) of that line's row. They take effect in
  `SCROLL_X` and `SCROLL_Y` from the line the VDC latches them for, the same way the picture
  changes: these are the X latched for the line and the background row it drew.
- Outside the display, `LINE` isn't 0: it is the VDC's counter, which counts on through blanking
  and starts again from 0 at the first displayed line. `SCROLL_X` and `SCROLL_Y` aren't `BXR` and
  `BYR` there: they keep the values the VDC latched last. So tell those rows by `FLAGS` bit 3, as
  in the harness's dumps, never by `LINE`.
- `MWR_LATCHED` is the MWR the line was drawn with, but Mesen 2.1.1 never latches bit 7 (CG mode),
  so it is 0 here, which is what Mesen draws with.

The screenshot's width follows the VCE's dot clock: 256 (5.37 MHz), 341 (7.16 MHz) or 512
(10.74 MHz). This is Mesen's default framing, with its 18-dot borders at 5.37 MHz trimmed from
each side. Rows outside the displayed area are in the screenshot as the border colour. On a
SuperGrafx, only the first VDC is dumped.

In `palette-writes.bin`, every byte written to the VCE's colour data ($0404 low, $0405 high) is a
row, since each one changes the colour on its own. `dot` counts pixels of the VCE's current dot
clock from the start of the line: Mesen's master clock position (0-1364) divided by the clock
divider (4, 3 or 2 for 5.37, 7.16 or 10.74 MHz). Mesen draws its line up to that pixel before the
write, so the write shows from that pixel of Mesen's full line on. The screenshot starts later in
the line (Mesen's left overscan and the border the script trims), so the write shows from
screenshot column `dot` − 48, 72 or 120 (divider 4, 3 or 2) on, assuming Mesen's left overscan
setting is 0, its default, which the wrapper uses. A write whose column is negative shows from the
line's first pixel; one whose column is at or past the screenshot's width shows from the next line
on.

The script sees these writes where games map the I/O page, logical $0000-$1FFF (MPR0 = $FF, so
the VCE is at $0400-$07FF): Mesen 2.1.1 doesn't call scripts back on writes to palette memory
itself, and doesn't map the I/O page to an address scripts can watch in every bank. A game that
writes colours through another bank gets the missed-write warning.

### Gaps and limits

- **No scanline event.** Mesen's Lua API has none. The script uses the debugger's step command
  to stop at every line of the dumped frame, then reads `emu.getState()`. That makes the frame
  slow (a fraction of a second), but no other frame is affected.
- **Per-line VRAM and sprite memory changes are lost.** VRAM and OAM (SAT) are one copy, from
  the first displayed line, so a change during the display is in the dump only as it was on that
  line, plus a warning with the number of bytes that changed. A reference mismatch on such a
  frame can come from this. Palette writes are logged instead (see the output files), with two
  limits: a SNES CPU write to CGRAM while the PPU draws gets a guessed colour index, and a PC
  Engine colour write through a bank other than MPR0 is missed; each gives a warning.
- **Enums missing from `getState()`.** SNES WBGLOG, WOBJLOG and CGWSEL bits 4-7 are stored as
  enums that `getState()` doesn't return. The script keeps the last value written to $212A,
  $212B and $2130 instead. If none was written after the script started, which is always the
  case after a savestate load, those bits are 0 and `info.txt` says so. To get them, start the
  script before the game sets them, for example from power-on with a later `frame`.
- **Not supported:** SNES high-resolution and interlaced frames (Mesen's buffer is then
  512 × 478), and a PC Engine frame that changes dot clock partway down. In both cases the dump
  fails rather than writing a picture whose rows don't match the register rows.
- The screenshot goes through Mesen's video filter, so its colours follow Mesen's video
  settings (brightness, contrast, palette and so on). The headless wrapper runs with Mesen's
  defaults. From the script window, reset the video settings first. A filter that changes the
  frame's size, such as NTSC, makes the dump fail. Mesen's overscan cropping doesn't affect it.
- Mesen fills VRAM and palette memory with random values at power-on. A game that doesn't clear
  them leaves noise in the dump's unused areas.

### Checking the script

```sh
MESEN=/path/to/Mesen tools/dump/test/check.sh [work-dir]
```

This needs [cc65](https://cc65.github.io) (`ca65`, `ld65`) and Python 3. It first runs
`test/bios-check.sh`, which needs neither Mesen nor a System Card nor a disc, so it also runs on
its own (`tools/dump/test/bios-check.sh [work-dir]`): it gives the wrapper a stand-in for Mesen,
a made-up `.cue` with its tracks and a 256 KB file of zeros, and checks each refusal above (with
Mesen never started) and that a complete `.cue` gets the card copied into both home folders.
No real CD dump runs in CI. Then it assembles the two
test ROMs in `test/` (`snes-test.s` and `pce-test.s`, written for this check and free to
redistribute), dumps frame 10 of each (and SNES frame 1), and checks the dumps against what the
ROMs write (`test/check.py`):

- Every register field, each set to a distinctive value, and the rows where they change
  (HDMA, raster and V-IRQ writes, forced blank at the top of the SNES screen).
- A frame counter that scrolls the picture and is written to VRAM and palette memory late in
  vertical blank (and on SNES, in forced blank). The screenshot, the register rows and the
  memory must all show the same frame, which catches a stale screenshot from frame skipping and
  a memory snapshot taken before the game's uploads.
- The memory-changed warning, from a VRAM write during the PC Engine frame, and its absence for
  an upload early in vertical blank, before Mesen's frame ends (the test ROM's display ends at
  scanline 251, Mesen's frame at 256).
- The palette writes files: an HDMA gradient on SNES colour 0 (one write per line, and one before
  the first displayed line that must be in `cgram.bin` instead), and a raster palette swap on the
  PC Engine, written one byte at a time, then undone through MPR1, which the log must miss and
  warn about.
- The no-displayed-line warning, from SNES frame 1, which is in forced blank throughout.
- The screenshot's edges against the rows' scroll values, horizontally and vertically.

It also checks that a failed dump makes Mesen exit with 1, both when the script loads and from
a callback during emulation.

CI runs this check on every commit, in each commit's `test` job (`.github/workflows/test.yml`),
on Ubuntu 24.04 with Mesen 2.1.1's Linux x64 release (pinned by its SHA-256) and cc65 from apt.
It needs no display. To reproduce it on Ubuntu or Debian:

```sh
sudo apt-get update
sudo apt-get install cc65 libsdl2-2.0-0
curl -LO https://github.com/SourMesen/Mesen2/releases/download/2.1.1/Mesen_2.1.1_Linux_x64.zip
echo "7a9947575cc198209f743fef83fb2b702b786ea705506bdf3f2aea01ab7c1ce9  Mesen_2.1.1_Linux_x64.zip" |
  sha256sum -c
unzip Mesen_2.1.1_Linux_x64.zip Mesen && chmod +x Mesen
MESEN=$PWD/Mesen tools/dump/test/check.sh
```

To move CI to a newer Mesen, change the URL and the SHA-256 in the workflow's install step
(GitHub's release page lists each file's SHA-256).
