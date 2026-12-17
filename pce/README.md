# PC Engine

The PC Engine's (TurboGrafx-16's) video hardware, `pce/pce.zgal`, is a compute shader that draws a
frame from the memories of its two chips: the VDC (HuC6270), which makes the picture from 64 KB of
VRAM, and the VCE (HuC6260), which holds the 512 colours. They're loaded from dumps in the layout
the game harness's [docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md)
defines.

It takes two compute passes, neither with shared memory:

1. `SelectLineSprites`, one invocation a line, finds the first 16 columns of sprite pixels on its line
   in the sprite attribute table (SAT).
2. `Vdc`, one invocation a pixel, draws the background and the line's sprites, and keeps whichever is
   in front.

Both use their line's row of `registers.bin`, which holds the scroll and the settings the line was
drawn with. An animated scene has two passes before these, `AnimateMemory` and `AnimateRegisters`,
which write the game frame's memory and each line's registers ([Animation](#animation)).

The reference for how the hardware behaves is Beetle PCE Fast, whose pictures the scenes must match.
Its colours are already sRGB, so they're stored in the picture as they are.

## Scenes

The PC Engine CD's scenes, which this renderer draws too, are in [pcecd/](../pcecd/README.md). The
HuCards' are listed in `pce/games.mk`. A scene is a frame of a game, whose dump is in
`pce/<scene>/assets`, and the 119 frames after it, in `assets/animation`. Its program,
`pce/<scene>/<scene>.zgal`, runs the `PceScene` app of `pce/scene.zgal`: `PceGraph` at the picture's
width, and the game's clock. After the last frame it starts again from the first, with a visible jump.

- `gunhed_fortress`, `gunhed_towers`: Gunhed's levels, whose scenery is the background.
- `gunhed_boss`: a Gunhed boss. It's made of sprites over a background of stars.

## Animation

Gunhed's three scenes are animated from dumps of the game's own frames, none by hand. Between frames
Gunhed scrolls the background, moves its sprites, cycles a few colours, and redraws tiles and parts of
the tile map. The dumps hold all of it, so every frame can be checked against the emulator's picture:
all 360 match it exactly.

| Scene | What changes |
|---|---|
| `gunhed_fortress` | The scroll, the sprites, three background colours, the score's tiles and rows of the level |
| `gunhed_towers` | The scroll, the sprites, three background and three sprite colours, the score's tiles and rows of the level |
| `gunhed_boss` | The horizontal scroll, the sprites and three sprite colours |

`assets/animation` holds only what changes from frame to frame, in little-endian files that the shader
reads as they are:

| File | Contents |
|---|---|
| `blocks.bin` | The number of frames and of changing blocks of 32 bytes (32 bits each), then the blocks' numbers (2096 of 16 bits, of which the first ones are used). Blocks 0 to 2047 are VRAM's, 2048 to 2079 the palette's and 2080 to 2095 the SAT's |
| `contents.bin` | Every different 32 bytes that those blocks hold |
| `picks.bin` | For each frame, which of `contents.bin` each changing block holds (16 bits each) |
| `frames.bin` | For each frame, which of the strips in `strips.bin` are its own: the first, and the last one's number plus 1 (32 bits each). Frames with the same strips share them |
| `strips.bin` | The frames' strips: runs of lines that the registers draw as one. Each is 7 fields of 16 bits, the first line's number in the picture, then that line's horizontal and vertical scroll, flags, display line, MWR and HDR, as in `registers.bin`. In the display, the vertical scroll (in 9 bits) and the display line go up by 1 a line |
| `info.txt` | The recording, its frames, and which frames (from 1) differ from the emulator's picture, as `frame:pixels` (none do) |

The two passes write all of a frame's blocks and every line's registers, so no frame depends on the one
drawn before. Strips leave out the registers that the picture isn't drawn from, such as BXR as the game
wrote it, which a line may not have latched. The VCE's control register can't change.

Gunhed writes some of the score's tiles while the picture is drawn, so in 5 of the 360 frames the memory
at the frame's end isn't what its picture was drawn with. The import undoes the writes that came too
late.

To animate a scene, [import it](../tools/dump/README.md#importing-a-scene), then dump its frame again and
the ones after it, outside this repository, each into a directory named by its number, and import those:

```sh
for f in $(seq 6375 6494); do gth dump DATA_DIR RECORDING --frame $f --out DUMPS_DIR/$f; done
tools/animation/import-animation.py gunhed_fortress DUMPS_DIR
```

The game harness's cores now dump `perLine=yes` frames, which say what the game wrote while the picture
was drawn. The import takes such writes only when the picture is the same without them, and then holds
the memory as the picture started. It refuses the others, so frames with late writes like the ones above
can't be animated from new dumps until it learns them ([tools/dump/README.md](../tools/dump/README.md),
"`gth dump`").

The files grow with the number of frames: 120 of Gunhed's take 69 to 77 KB, most of it the SAT.

## Supported

- The background: 4-bit tiles with 16 palettes, and tile maps (the BAT) of 32, 64 or 128 by 32 or 64
  tiles, as MWR sets.
- Sprites: all 64 of the SAT, 16 or 32 pixels wide by 16, 32 or 64 tall, with their 16 palettes,
  flips, and priority over the background. The first in the SAT is in front, and hides the others'
  pixels even where the background then covers it.
- The limit on a line's sprites: 16 columns of 16 pixels. A 32-pixel sprite is two, so the limit can
  leave only its left half. Sprites beside the display count too.
- Horizontal and vertical scroll, the background and the sprites turned on or off, and the tile map's
  size, each taken from the line's own row of registers. The committed scenes have one set of
  registers for the whole picture, so only made-up cases test changes between its lines.
- The display's width (HDW). A display narrower than the picture is centred in it, and the border's
  colour surrounds the display.
- Pictures 242 lines high, of the width given to `PceGraph`: the scenes' app, `PceScene`, gives 256
  pixels at the 5.37 MHz dot clock. At 7.16 MHz it's 352 in Beetle PCE Fast, and so in `gth dump`'s
  dumps, but 341 in Mesen's; at 10.74 MHz it's 512. Those widths are tested only with made-up cases.

## Not supported

- Colour changes partway through a frame (`palette-writes.bin`).
- Four-colour background tiles (MWR bits 0 and 1 both set) and sprites (MWR bits 2 and 3 at 1), and
  grayscale (VCE control bit 7): those register bits are ignored.
- The sprite collision and overflow flags, which don't change the picture.
- A display wider than the picture is cut off on the right. Beetle PCE Fast does so at 5.37 MHz,
  but crops the left too at the other dot clocks. It also shifts the picture for a few games'
  register values, which isn't done here.
- The SuperGrafx's second VDC.

## Beetle PCE Fast's shortcuts

The emulator isn't exact, and this follows it, not the hardware, where they differ:

- It draws a whole line at once, from the registers at the line's start. A change partway through a
  line shows from the next one.
- A line always gets its 16 sprite columns. The VDC fetches sprites between lines' displays, so
  register settings that leave it too little time for that show fewer.
- Background tiles 2048 to 4095 and sprite cells 512 to 1023, which can be named but are past the end
  of VRAM, are blank. `tools/dump/check-scene.py` wraps them to the start of VRAM instead.
- Its option to lift the sprite limit (`pce_fast_nospritelimit`) is taken to be off, its default:
  `info.txt` lists only the options a dump sets.

## Tests

`make test` and `make test-web` check every pixel of the pictures, the PC Engine CD's scenes too, against
the emulator and a redraw on the CPU:

- Each scene's frame 1 against the emulator's picture (`tests/reference/<scene>.png`).
- `tests/pce/background_test.py` draws Gunhed's scenes without their sprites, and random memory under
  each tile map size, with scrolls that change every line, lines with layers off, and several display
  widths, and compares each with `tools/dump/check-scene.py`'s redraw on the CPU. The expected and
  received pictures are in `build/screenshots/pce_background` (`build/screenshots-web` for the web).
- `tests/pce/sprites_test.py` does the same for made-up sprite tables: every size and flip, priorities,
  the display's edges, a line's limit, all 64 sprites, cells past VRAM, lines with layers off, and
  other display widths.
- `tests/pce/animation_test.py` draws a made-up animation, whose frames have random memory and strips of
  lines with their own scroll, layers, tile map size and display. Then it draws frames of each scene's
  animation, some after it starts again. It compares each with the same redraw of what
  `assets/animation` holds for it.

`make test-tools` tests `import-animation.py` on made-up dumps.
