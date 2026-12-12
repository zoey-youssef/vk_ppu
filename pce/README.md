# PC Engine

The PC Engine's (TurboGrafx-16's) video hardware, `pce/pce.zgal`, is a compute shader that draws a
frame from the memories of its two chips: the VDC (HuC6270), which makes the picture from 64 KB of
VRAM, and the VCE (HuC6260), which holds the 512 colours. They're loaded from dumps in the layout
[tools/dump/README.md](../tools/dump/README.md#pc-engine) describes. It draws the background;
sprites come next.

Each invocation draws one pixel, in workgroups of 8 x 8 and without shared memory. It uses its
line's row of `registers.bin`, which holds the scroll and the settings the line was drawn with.

The reference for how the hardware behaves is Beetle PCE Fast, whose pictures the scenes must match.
Its colours are already sRGB, so they're stored in the picture as they are.

## Scenes

Listed in `pce/games.mk`. A scene is one frame of a game, so it doesn't move. Its program,
`pce/<scene>/<scene>.zgal`, runs `PceGraph` at its picture's width, on the dumps in
`pce/<scene>/assets`.

- `gunhed_fortress`, `gunhed_towers`: Gunhed's levels, whose scenery is the background.
- `gunhed_boss`: a Gunhed boss. It's made of sprites over an empty background, so the picture is
  black until sprites are drawn.

## Supported

- The background: 4-bit tiles with 16 palettes, and tile maps (the BAT) of 32, 64 or 128 by 32 or 64
  tiles, as MWR sets.
- Horizontal and vertical scroll, the background turned on or off, and the tile map's size, each
  taken from the line's own row of registers. The committed scenes have one set of registers for the
  whole frame (`perLine=no`), so only made-up cases test changes between lines.
- The display's width (HDW). A display narrower than the picture is centred in it, and the border's
  colour surrounds the display.
- Pictures 242 lines high, of the width the scene's program gives: 256 pixels at the 5.37 MHz dot
  clock. At 7.16 MHz it's 352 in Beetle PCE Fast, and so in `gth dump`'s dumps, but 341 in Mesen's;
  at 10.74 MHz it's 512. Those widths are tested only with made-up cases.

## Not supported

- Sprites. The sprite attribute table (`sat.bin`) is loaded but not used.
- Colour changes partway through a frame (`palette-writes.bin`).
- Four-colour background tiles (MWR bits 0 and 1 both set) and grayscale (VCE control bit 7): those
  register bits are ignored.
- A display wider than the picture is cut off on the right. Beetle PCE Fast does so at 5.37 MHz,
  but crops the left too at the other dot clocks. It also shifts the picture for a few games'
  register values, which isn't done here.
- The SuperGrafx's second VDC.

Tiles 2048 to 4095, which a tile map entry can name but which are past the end of VRAM, are blank, as
in Beetle PCE Fast. `tools/dump/check-scene.py` wraps them to the start of VRAM instead.

## Tests

`make test` and `make test-web` check the background in two ways, both exact:

- Each scene's frame 1 against the emulator's picture, except for the pixels of sprites, which
  `tests/reference/<scene>.mask.png` marks. `tests/pce/background_test.py --write-masks` writes the
  masks from the dumps' sprite tables, and `make test-scripts` checks that they still match. Once
  sprites are drawn, the masks go.
- `tests/pce/background_test.py` draws the scenes without their sprites, and random memory under each
  tile map size, with scrolls that change every line, lines with layers off, and several display
  widths, and compares each with `tools/dump/check-scene.py`'s redraw on the CPU. The expected and
  received pictures are in `build/screenshots/pce_background` (`build/screenshots-web` for the web).
