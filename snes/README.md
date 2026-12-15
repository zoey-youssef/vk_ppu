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
   `cgram-writes.bin`: the scene's app says which (`paletteWrites`). An animated scene has
   `AnimatedPalettes`, which takes the game frame's colours from the [animation](#animation).
2. `SelectLineSprites`, one invocation a line, picks the line's sprite tiles, 8 pixels each. It goes
   through OAM from the front sprite until the line has 32 sprites, then back from the last of them
   until it has 34 tiles, as the PPU does: past that limit it's the front sprites that lose tiles.
3. `Ppu`, one invocation a pixel, draws the picture, in workgroups of 16 x 16 and without shared
   memory. It finds each background's pixel and the front sprite's, then the front-most opaque one on
   the main screen and on the sub screen, by the mode's order of layers and priorities, and mixes
   them with colour math. In Mode 7 it finds the one background's pixel by taking the column and line
   through the line's matrix to a place on the map.

Before them, an animated scene's `AnimateMemory` and `AnimateRegisters` put the game frame's memory
and registers in place. Each line is drawn from its own row of `registers.bin`. The reference is
Snes9x, whose pictures the scenes must match, and the PPU follows it where the two differ
([Snes9x's colour math](#snes9xs-colour-math), [Mode 7's mirrored lines](#mode-7s-mirrored-lines)).

## Scenes

Listed in `snes/games.mk`. A scene is a frame of a game, whose dump is in `snes/<scene>/assets`, with
the emulator's picture in `tests/reference/<scene>.png`, and the 119 frames after it, in
`assets/animation`. Its program, `snes/<scene>/<scene>.zgal`, runs its game's app (`snes/dkc.zgal`,
`snes/fzero.zgal`): `SnesGraph`, with the scene's palette writes or not, and the game's clock. After
the last frame it starts again from the first, with a visible jump. Scenes are imported from the
harness's dumps ([Importing a scene](../tools/dump/README.md#importing-a-scene)).

- `dkc_jungle`: Donkey Kong Country's first jungle level, scrolling to the right, with Donkey Kong
  and a Kremling. Background mode 1, with BG3's priority tiles in front, colour math on BG2
  (subtract the fixed colour, halved), and an HDMA gradient that writes a colour on 113 lines.
  `tools/dump/check-scene.py` redraws it exactly.
- `fzero_mute_city`: F-Zero's first track, Mute City I, with the player's car following a rival's round
  a corner that turns the track by some 110 degrees. The sky and the skyline are background mode 1, in
  the top 47 lines, and the track below them is Mode 7, whose matrix changes on most lines. In the
  colour window, colour math adds the fixed colour for the red of the power bar and a haze at the
  horizon, and subtracts it for the shadow of the player's car. `tools/dump/check-scene.py` redraws it
  exactly.

## Animation

The scenes are animated from dumps of the games' own frames, none by hand: the scene's, then the ones
after it. Between `dkc_jungle`'s frames the game scrolls the three backgrounds (BG3 in 4 bands down
the picture), moves its sprites, and writes their tiles, columns of the level and a sprite palette.
Between `fzero_mute_city`'s it turns Mode 7's matrix, moves its centre and scroll, scrolls the
skyline, moves its sprites, and writes their tiles, some colours and the part of the track that comes
into Mode 7's map. The dumps hold all of it, so every frame can be checked against the emulator's
picture: all 120 of each scene match it exactly, at 5 bits a channel ([Snes9x's colour
math](#snes9xs-colour-math)).

`assets/animation` holds only what changes from frame to frame, in little-endian files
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
drawn (an HDMA gradient), each from the first line drawn with it, over the frame's CGRAM. `dkc_jungle`
has 2 different gradients in its 120 frames.

`AnimateMemory` writes all of a frame's blocks, and `AnimateRegisters` every field that changes, on
every line, so no frame depends on the one drawn before. `AnimatedPalettes` works out each line's
colours from the frame's list, in place of the scene's `cgram-writes.bin`.

To animate a scene, [import it](../tools/dump/README.md#importing-a-scene), then dump its frame again and
the ones after it, outside this repository, each into a directory named by its number, and import those:

```sh
for f in $(seq 4150 4269); do gth dump DATA_DIR RECORDING --frame $f --out DUMPS_DIR/$f; done
tools/animation/import-animation.py dkc_jungle DUMPS_DIR
```

The dumps must be `perLine=yes`. They then say what each line was drawn with, so the import has no
late writes to undo, as it does on the other systems. It refuses a frame that writes VRAM or OAM while
its picture is drawn, or that is in high resolution, and an animation where no block of memory
changes, or no register and no colour down the picture, as ZGAL can't load an empty file. It takes
what `tools/dump/check-scene.py` draws, which has mosaic: the renderer doesn't draw that ([Not
supported](#not-supported)).

The files grow with the number of frames. `dkc_jungle`'s 120 take 121 KB, most of it tiles and OAM.
`fzero_mute_city`'s take 597 KB: 343 KB are `changes.bin`, as Mode 7's matrix changes on up to 160
lines of a frame and no two frames have the same registers.

## Supported

- Background modes 0, 1 (with or without BG3's priority tiles in front) and 3: 2, 4 and 8 bits a
  pixel, planar, with mode 0's 32 colours for each background.
- Mode 7: one background, of 128 x 128 tiles with a colour a pixel, rotated, scaled and sheared by a
  matrix (M7A to M7D) around a centre (M7X, M7Y: 13 bits, signed, like its scroll, M7HOFS and
  M7VOFS). M7SEL flips the picture both ways, and says what shows outside the map: the map again,
  nothing, or tile 0. All of it is per line, so a game can draw a floor in perspective, under a sky in
  another mode.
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

Only what the scenes' 240 frames use has been compared with Snes9x's pictures: mode 1 with BG3's
priority tiles in front, 8 x 8 tiles, 32 and 64-entry-wide maps, Mode 7 without flips on a map that
wraps, below mode 1 and with a matrix that changes on most lines, a halved subtraction of the fixed
colour on BG2, adding and subtracting it in the colour window, at full brightness, the HDMA colour
writes, and sprites of 8 x 8 and 16 x 16 pixels, some flipped horizontally, all at priority 3, with at
most 22 sprites and 27 tiles on a line. The rest is checked only against `tools/dump/check-scene.py`'s
redraw. That is itself matched to Snes9x, on the scenes and on 1000 generated ROMs, 200 in each of
modes 0, 1, 1 with BG3 in front, 3 and 7, with random memory and registers ([Checking the SNES redraw
against Snes9x](../tools/dump/README.md#checking-the-snes-redraw-against-snes9x)). What only those
back:

- Mode 7's flips, and what's outside its map but the map again;
- backgrounds: modes 0 and 3, 16 x 16 tiles and 64-entry-tall maps;
- sprites: the other sizes and priorities, vertical flips, OBSEL's base and gap, the limits of 32
  sprites and 34 tiles, priority rotation, and their window and colour math;
- the layers' windows, clipping to black, colour math with the sub screen, halved sums, and the
  brightness.

## Not supported

- Modes 2, 4, 5 and 6: a line in one of them shows no background, only the sprites and the backdrop,
  with their colour math.
- Mode 7's second background (EXTBG, SETINI's bit 6), which is ignored.
- Mosaic, offset-per-tile, direct colour (CGWSEL bit 0, in modes 3 and 7), high resolution and
  pseudo-hires, interlace (the sprites' too) and 239-line pictures (a 239-row `registers.bin` doesn't
  load): those register bits are ignored.
- VRAM and OAM writes while the picture is drawn (`vram-writes.bin`, `oam-writes.bin`): the
  renderer reads them as the display started, so a scene must have none.

## Snes9x's colour math

Snes9x dims both colours to the brightness first, rounding each, and clips a sum at the dimmed white,
where the PPU adds first and dims the result. Before halving a difference it also clears the lowest
red and blue bit of the colour it subtracts. And its greens have a sixth bit, a copy of the top one,
which carries into a halved sum where both greens are 16 or more. The renderer does the same (the
harness's docs/dump.md, "Super Nintendo", has all but the carry), so it can be a level of 31 off the
hardware in fades, halved differences and halved sums, where it matches Snes9x.

The renderer doesn't keep the sixth bit in its result, as Snes9x does. The pictures agree at 5 bits a
channel, so a scene's reference check has a tolerance (`tests/reference/<scene>.tolerance`), the
largest difference the sixth bit makes in it once widened to 8 bits: 4 in `dkc_jungle`, after a halved
subtraction, and 2 in `fzero_mute_city`, which halves nothing, so that the sixth bit is always the top
one's copy. Widened 5-bit levels are 8 or more apart, but near either end of the range a green level
one off, in the sixth bit's direction, can still be within 4 of Snes9x's (its green 3 is 12, our level
2 is 16), so the reference check can miss it. The exact comparison with `tools/dump/check-scene.py`'s
redraw ([Tests](#tests)) catches it.

## Mode 7's mirrored lines

With M7SEL's horizontal flip the PPU mirrors the whole line. Snes9x draws a line in runs of columns
that the windows leave alike (shown, clipped to black and given colour math, or not), and mirrors each
run within itself. The renderer does the same (`mirrored` in `snes.zgal`), on the main and the sub
screen apart, so a flipped Mode 7 line with a window matches Snes9x and not the hardware. Without
windows the two are the same.

It's a bug in Snes9x, which may be fixed in the harness's core later. The renderer and
`tools/dump/check-scene.py` can then mirror the whole line, and this goes.

## Tests

`make test` and `make test-web` check every pixel of the pictures, against the emulator and a redraw
on the CPU:

- Each scene's frame 1 against the emulator's picture (`tests/reference/<scene>.png`), at its
  tolerance.
- `tests/snes/backgrounds_test.py` draws the scenes with their sprites off, and random memory under
  each mode, with tile sizes, tile maps, scrolls and Mode 7's matrix, centre, flips and edges that
  change every line, the layers on and off,
  windows, colour math with random settings and brightness, forced blank, the modes not drawn, and
  colour writes. Mode 7 also has a case for each thing it does: what's outside the map, the flips, with
  and without windows, the ends of the centre's and scrolls' 13 bits, and a floor in perspective below
  mode 1. It compares each with `tools/dump/check-scene.py`'s redraw on the CPU, exactly.
- `tests/snes/sprites_test.py` does the same for the whole scenes, and for made-up sprite tables: every
  size and flip, priorities in each mode, both limits, priority rotation, tile addresses that change
  by line, the picture's edges, the sprites on each screen and in their window, and colour math.
- `tests/snes/animation_test.py` draws frames of each scene's animation, some after it starts again, and
  compares each with the same redraw of the memory, registers and colour writes that
  `assets/animation` holds for it. It does the same for a made-up animation of random frames, as a
  scene's picture can hide a change.

`make test-tools` tests `import-animation.py` on made-up dumps.

The expected and received pictures are in `build/screenshots/snes_backgrounds`, and the scenes'
animations' in `build/screenshots/snes_animation` (`build/screenshots-web` for the web).
