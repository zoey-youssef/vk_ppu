# Super Nintendo

The Super Nintendo's picture processing unit (PPU), `snes/snes.zgal`, is a compute shader that draws
a frame from the PPU's memory: VRAM, CGRAM (colours), OAM (the sprite table) and the registers each
line was drawn with, loaded from the game harness's dumps as they are (the harness's
[docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/4594161ccd7c773e7d585401a7e9648130c1b240/docs/dump.md#super-nintendo)
defines the files).

A frame is three passes:

1. `LinePalettes`, one invocation a colour, works out the colours each line was drawn with: CGRAM,
   with the game's writes to it while the picture was drawn (`cgram-writes.bin`) replayed line by
   line, as many as `line-writes.bin` says the line had. A scene whose colours didn't change has
   `SamePalettes` instead, which gives every line CGRAM's, as ZGAL can't load an empty
   `cgram-writes.bin`: the scene's app says which (`paletteWrites`).
2. `SelectLineSprites`, one invocation a line, picks the line's sprite tiles, 8 pixels each. It goes
   through OAM from the front sprite until the line has 32 sprites, then back from the last of them
   until it has 34 tiles, as the PPU does: past that limit it's the front sprites that lose tiles.
3. `Ppu`, one invocation a pixel, draws the picture, in workgroups of 16 x 16 and without shared
   memory. It finds each background's pixel and the front sprite's, then the front-most opaque one on
   the main screen and on the sub screen, by the mode's order of layers and priorities, and mixes
   them with colour math.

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

## Animation

`tools/animation/import-animation.py` makes a scene's animation from dumps of the game's own frames:
the scene's, then the ones after it. The renderer doesn't draw it yet. `assets/animation` holds only what changes from frame to frame, in little-endian files
that the shader reads as they are:

| File | Contents |
|---|---|
| `blocks.bin` | The number of frames and of changing blocks of 32 bytes (32 bits each), then the blocks' numbers (2082 of 16 bits, of which the first ones are used). Blocks 0 to 2047 are VRAM's, 2048 to 2063 CGRAM's and 2064 to 2080 OAM's |
| `contents.bin` | Every different 32 bytes that those blocks hold |
| `picks.bin` | For each frame, which of `contents.bin` each changing block holds (16 bits each) |
| `changes.bin` | Lists of changes down the picture, each in the order of their lines: the line, the register field (its number in a row of `registers.bin`) or the colour, and the value it has from that line on (16 bits each) |
| `frames.bin` | For each frame, where its two lists in `changes.bin` start and end (4 numbers of 32 bits): the registers', then the colours'. Frames with the same list share it |
| `info.txt` | The recording, its frames, and which frames (from 1) differ from the emulator's picture, as `frame:pixels` |

The registers' list has every field that changes over the animation, from line 0, and again at each
line where it changes. The colours' list has the colours that the game wrote while the picture was
drawn (an HDMA gradient), each from the first line drawn with it, over the frame's CGRAM.

To animate a scene, [import it](../tools/dump/README.md#importing-a-scene), then dump its frame again and
the ones after it, outside this repository, each into a directory named by its number, and import those:

```sh
for f in $(seq 4150 4269); do gth dump DATA_DIR RECORDING --frame $f --out DUMPS_DIR/$f; done
tools/animation/import-animation.py dkc_jungle DUMPS_DIR
```

The dumps must be `perLine=yes`. They then say what each line was drawn with, so the import has no late
writes to undo, as it does on the other systems. It refuses a frame that writes VRAM or OAM while its
picture is drawn, or that is in high resolution, and an animation where no block of memory changes, or
no register and no colour down the picture, as ZGAL can't load an empty file. It takes what
`tools/dump/check-scene.py` draws, which has Mode 7 and mosaic: the renderer doesn't draw those yet
([Not supported](#not-supported)).

## Supported

- Background modes 0, 1 (with or without BG3's priority tiles in front) and 3: 2, 4 and 8 bits a
  pixel, planar, with mode 0's 32 colours for each background.
- Tile maps of 32 or 64 by 32 or 64 entries (BGnSC), with each entry's flips, palette and priority,
  and 8 x 8 or 16 x 16 tiles (BGMODE's bits 4 to 7).
- Each background's horizontal and vertical scroll, tile map and tiles' base, and the mode, all per
  line.
- Sprites: the 8 pairs of sizes, their tiles' base and gap (OBSEL), flips, palettes, 4 priorities
  among the backgrounds of each mode, X from -256 and Y wrapping to the top, and priority rotation
  (OAMADD). Each line has at most 32 sprites and 34 of their tiles. As in Snes9x, a sprite at X -256
  shows nothing but counts towards both, with its whole width. OBSEL and OAMADD are per line.
- The main and sub screens (TM, TS), the two windows with their inversion and logic, per layer
  (TMW, TSW) and for colour math (the colour window), and colour math: adding or subtracting the sub
  screen or the fixed colour (COLDATA), halved or not, clipped to black or prevented by region, per
  layer and the backdrop (CGWSEL, CGADSUB). Sprites with palettes 0 to 3 never take it.
- The brightness (INIDISP) and forced blank, which is black.
- Colour writes while the picture is drawn (HDMA gradients), replayed line by line.
- Pictures of 224 lines.

Only what `dkc_jungle` uses has been compared with a Snes9x picture: mode 1 with BG3's priority
tiles in front, 8 x 8 tiles, 32 and 64-entry-wide maps, a halved subtraction of the fixed colour on
BG2 at full brightness, the HDMA colour writes, and sprites of 8 x 8 and 16 x 16 pixels, some flipped
horizontally, all at priority 3, with at most 11 sprites and 13 tiles on a line. The rest is checked
only against `tools/dump/check-scene.py`'s redraw, which is itself matched to Snes9x on that one
scene:

- backgrounds: modes 0 and 3, 16 x 16 tiles and 64-entry-tall maps;
- sprites: the other sizes and priorities, vertical flips, OBSEL's base and gap, the limits of 32
  sprites and 34 tiles, priority rotation, and their window and colour math;
- the windows, clipping and preventing colour math, colour math with the sub screen, adding, and the
  brightness.

## Not supported

- Mode 7 (SN5), and modes 2, 4, 5 and 6: a line in one of them shows no background, only the sprites
  and the backdrop, with their colour math.
- Mosaic, offset-per-tile, direct colour (CGWSEL bit 0, in mode 3), high resolution and
  pseudo-hires, interlace (the sprites' too) and 239-line pictures (a 239-row `registers.bin` doesn't
  load): those register bits are ignored.
- VRAM and OAM writes while the picture is drawn (`vram-writes.bin`, `oam-writes.bin`): the
  renderer reads them as the display started, so a scene must have none.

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
  tolerance.
- `tests/snes/backgrounds_test.py` draws the scenes with their sprites off, and random memory under
  each mode, with tile sizes, tile maps and scrolls that change every line, the layers on and off,
  windows, colour math with random settings and brightness, forced blank, the modes not drawn, and
  colour writes. It compares each with `tools/dump/check-scene.py`'s redraw on the CPU, exactly.
- `tests/snes/sprites_test.py` does the same for the whole scenes, and for made-up sprite tables: every
  size and flip, priorities in each mode, both limits, priority rotation, tile addresses that change
  by line, the picture's edges, the sprites on each screen and in their window, and colour math.

The expected and received pictures of both tests are in `build/screenshots/snes_backgrounds`
(`build/screenshots-web` for the web).
