# Genesis

The Genesis's (Mega Drive's) video display processor (VDP), `genesis/genesis.zgal`, is a compute
shader that draws a frame from the VDP's memory: VRAM, CRAM (colours), VSRAM (vertical scrolls) and
the registers, loaded from dumps in the layout
[tools/dump/genesis.md](../tools/dump/genesis.md#output-files) describes. It draws planes A and B
and the window; sprites come next.

Each invocation draws one pixel, in workgroups of 8 x 8 and without shared memory (a 320-pixel line
wouldn't fit WebGPU's 256 invocations a workgroup). It finds its layers' pixels, then keeps the
front-most opaque one: plane B, then A or the window, each behind those with priority, over the
backdrop colour.

The reference for how the hardware behaves is Genesis Plus GX, whose pictures the scenes must match.

## Scenes

Listed in `genesis/games.mk`. A scene is one frame of a game, so it doesn't move. Its program,
`genesis/<scene>/<scene>.zgal`, runs `GenesisGraph` at its picture's size, on the dumps in
`genesis/<scene>/assets`.

- `truxton_fortress`, `truxton_base`, `truxton_lightning`: Truxton. The level is planes A and B
  scrolled as a whole, and the status column on the right is the window.

## Supported

- Planes A and B: 4-bit tiles with palettes, flips and priority, and planes of 32, 64 or 128 cells
  a side (up to 8 KB of tile map).
- Horizontal scroll by screen, by 8-line cell or by line. Vertical scroll by screen or by column of
  16 pixels, including the partial column at the left edge.
- The window, left or right of a column and above or below a row, and the VDP's bug in plane A's
  first partial column beside a window on the left.
- 320-pixel (H40) and 256-pixel (H32) pictures, 224 or 240 lines high. The scene's program gives the
  size, and its registers must agree.

## Not supported

- Sprites.
- Shadow and highlight.
- Register, scroll or colour changes partway through a frame: the whole frame uses the dump's values.
- The display turned off, the left column blanked, reduced colours (register 0 bit 2 clear),
  interlace, mode 4 (Master System) and 128 KB of VRAM: those register bits are ignored.
- The invalid plane sizes (64 x 128 cells and larger, or either size field set to 2).

## Tests

`make test` and `make test-web` check the planes in two ways, both exact:

- Each scene's frame 1 against the emulator's picture, except for the pixels of sprites, which
  `tests/reference/<scene>.mask.png` marks. `tests/genesis/planes_test.py --write-masks` writes the
  masks from the dumps' sprite lists, and `make test-scripts` checks that they still match. Once sprites are drawn, the masks go.
- `tests/genesis/planes_test.py` draws the scenes without their sprites, and random memory under
  each supported scroll mode, plane size and window position, and column scroll beside a window on
  either side, and compares each with
  `tools/dump/check-scene.py`'s redraw on the CPU. The expected and received pictures are in
  `build/screenshots/genesis_planes` (`build/screenshots-web` for the web).
