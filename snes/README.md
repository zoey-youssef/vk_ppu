# Super Nintendo

The Super Nintendo's picture processing unit (PPU), `snes/snes.zgal`, is a compute shader that draws
a frame from the PPU's memory: VRAM, CGRAM (colours) and the registers each line was drawn with,
loaded from the game harness's dumps as they are (the harness's
[docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/4594161ccd7c773e7d585401a7e9648130c1b240/docs/dump.md#super-nintendo)
defines the files). It draws the backgrounds; sprites come next.

A frame is two passes:

1. `LinePalettes`, one invocation a colour, works out the colours each line was drawn with: CGRAM,
   with the game's writes to it while the picture was drawn (`cgram-writes.bin`) replayed line by
   line, as many as `line-writes.bin` says the line had. A scene whose colours didn't change has
   `SamePalettes` instead, which gives every line CGRAM's, as ZGAL can't load an empty
   `cgram-writes.bin`: the scene's app says which (`paletteWrites`).
2. `Ppu`, one invocation a pixel, draws the picture, in workgroups of 16 x 16 and without shared
   memory. It finds each background's pixel, then the front-most opaque one on the main screen and
   on the sub screen, by the mode's order of layers and priorities, and mixes them with colour math.

Each line is drawn from its own row of `registers.bin`. The reference is Snes9x, whose pictures the
scenes must match, and the PPU follows it where the two differ ([Snes9x's colour math](#snes9xs-colour-math)).

## Scenes

Listed in `snes/games.mk`. A scene is a frame of a game, whose dump is in `snes/<scene>/assets`, with
the emulator's picture in `tests/reference/<scene>.png`. Its program, `snes/<scene>/<scene>.zgal`,
runs its game's app (`snes/dkc.zgal`): `SnesGraph`, with the scene's palette writes or not. Scenes
are imported from the harness's dumps ([Importing a scene](../tools/dump/README.md#importing-a-scene)).

- `dkc_jungle`: Donkey Kong Country's first jungle level, scrolling to the right, with Donkey Kong
  and a Kremling. Background mode 1, with BG3's priority tiles in front, colour math on BG2
  (subtract the fixed colour, halved), and an HDMA gradient that writes a colour on 113 lines.
  `tools/dump/check-scene.py` redraws it exactly.

Until the sprites are drawn, a scene's frame 1 is checked against the emulator's picture outside
its sprites' pixels, which `tests/reference/<scene>.mask.png` marks
([Tests](#tests)).

## Supported

- Background modes 0, 1 (with or without BG3's priority tiles in front) and 3: 2, 4 and 8 bits a
  pixel, planar, with mode 0's 32 colours for each background.
- Tile maps of 32 or 64 by 32 or 64 entries (BGnSC), with each entry's flips, palette and priority,
  and 8 x 8 or 16 x 16 tiles (BGMODE's bits 4 to 7).
- Each background's horizontal and vertical scroll, tile map and tiles' base, and the mode, all per
  line.
- The main and sub screens (TM, TS), the two windows with their inversion and logic, per background
  (TMW, TSW) and for colour math (the colour window), and colour math: adding or subtracting the sub
  screen or the fixed colour (COLDATA), halved or not, clipped to black or prevented by region, per
  layer and the backdrop (CGWSEL, CGADSUB).
- The brightness (INIDISP) and forced blank, which is black.
- Colour writes while the picture is drawn (HDMA gradients), replayed line by line.
- Pictures of 224 lines.

Only what `dkc_jungle` uses has been compared with a Snes9x picture: mode 1 with BG3's priority
tiles in front, 8 x 8 tiles, 32 and 64-entry-wide maps, a halved subtraction of the fixed colour on
BG2 at full brightness, and the HDMA colour writes. The rest (modes 0 and 3, 16 x 16 tiles,
64-entry-tall maps, the windows, clipping and preventing colour math, colour math with the sub
screen, adding, and the brightness) is checked only against `tools/dump/check-scene.py`'s redraw,
which is itself matched to Snes9x on that one scene.

## Not supported

- Sprites (SN2): OAM is in the dumps, but isn't read. Sprites' layers and windows are ignored, and
  colour math never sees a sprite.
- Mode 7 (SN5), and modes 2, 4, 5 and 6: a line in one of them shows no background, only the backdrop,
  with its colour math.
- Mosaic, offset-per-tile, direct colour (CGWSEL bit 0, in mode 3), high resolution and
  pseudo-hires, interlace and 239-line pictures (a 239-row `registers.bin` doesn't load): those
  register bits are ignored.
- VRAM and OAM writes while the picture is drawn (`vram-writes.bin`, `oam-writes.bin`): the
  renderer reads VRAM as the display started, so a scene must have none.

## Snes9x's colour math

Snes9x dims both colours to the brightness first, rounding each, and clips a sum at the dimmed white,
where the PPU adds first and dims the result. Before halving a difference it also clears the lowest
red and blue bit of the colour it subtracts. The renderer does the same (the harness's
docs/dump.md, "Super Nintendo"), so it can be a level of 31 off the hardware in fades and halved
differences, where it matches Snes9x.

Snes9x also keeps a sixth bit of green through colour math, which the renderer doesn't have. The
pictures agree at 5 bits a channel, so a scene's reference check has a tolerance of 4
(`tests/reference/<scene>.tolerance`): the largest difference the sixth bit makes once widened to
8 bits. Widened 5-bit levels are 8 or more apart, but near either end of the range a green level one
off, in the sixth bit's direction, can still be within 4 of Snes9x's (its green 3 is 12, our level 2
is 16), so the reference check can miss it. The exact comparison with `tools/dump/check-scene.py`'s
redraw ([Tests](#tests)) catches it.

## Tests

`make test` and `make test-web` check every pixel of the pictures, against the emulator and a redraw
on the CPU:

- Each scene's frame 1 against the emulator's picture (`tests/reference/<scene>.png`), at its
  tolerance and outside its mask: every pixel where one of the scene's sprites is opaque, drawn with
  `tools/dump/check-scene.py`'s sprite code. `tests/snes/backgrounds_test.py --write-masks` writes
  them, and `--check-masks`, which `make test-scripts` runs, checks that each one is exactly that.
- `tests/snes/backgrounds_test.py` draws the scenes with their sprites off, and random memory under
  each mode, with tile sizes, tile maps and scrolls that change every line, the layers on and off,
  windows, colour math with random settings and brightness, forced blank, the modes not drawn, and
  colour writes. It compares each with `tools/dump/check-scene.py`'s redraw on the CPU, exactly. The
  expected and received pictures are in `build/screenshots/snes_backgrounds` (`build/screenshots-web`
  for the web).
