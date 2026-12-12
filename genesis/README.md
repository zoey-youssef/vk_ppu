# Genesis

The Genesis's (Mega Drive's) video display processor (VDP), `genesis/genesis.zgal`, is a compute
shader that draws a frame from the VDP's memory: VRAM, CRAM (colours), VSRAM (vertical scrolls) and
the registers, loaded from dumps in the layout
[tools/dump/genesis.md](../tools/dump/genesis.md#output-files) describes.

A frame is three passes:

1. `FindSprites`, a single invocation, walks the sprite table's linked list once and writes the
   sprites, decoded, in the list's order.
2. `SelectLineSprites`, one invocation a line, picks the first sprites in the list that cover the
   line, up to the VDP's limits or a sprite that masks the rest.
3. `Vdp`, one invocation a pixel, draws the picture, in workgroups of 8 x 8 and without shared memory
   (a 320-pixel line wouldn't fit WebGPU's 256 invocations a workgroup). It finds its layers' pixels,
   then keeps the front-most opaque one. From the back: the backdrop colour, plane B, A or the window,
   sprites, then the same layers' pixels with priority. Where sprites overlap, the first one in the
   list that is opaque there is the sprites' pixel, even if a later one has priority.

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
- The window, which replaces plane A left or right of a column, on whole lines above or below a row,
  or both at once, up to the whole screen. Beside a window on the left, the VDP's bug in plane A's
  first partial column.
- Sprites: up to 80 in the list in H40 and 64 in H32, of 1 to 4 cells a side, with palettes, flips and
  priority.
- The limits on a line's sprites: the first 20 in H40, 16 in H32, and their first 320 or 256 pixels.
  Sprites beside the screen count towards both.
- Masking: a sprite at x 0 in the table hides the ones after it on a line where a sprite at another x
  came before it, or where the line before reached its limit of pixels. For the first line, that's the
  last line of the frame before, which a dump doesn't hold: it's taken to have been the same frame.
- 320-pixel (H40) and 256-pixel (H32) pictures, 224 or 240 lines high. The scene's program gives the
  size, and its registers must agree.

## Not supported

- Shadow and highlight (register 12 bit 3), which no scene turns on.
- Register, scroll or colour changes partway through a frame: the whole frame uses the dump's values,
  and no scene needs more.
- The display turned off, the left column blanked, reduced colours (register 0 bit 2 clear),
  interlace, mode 4 (Master System) and 128 KB of VRAM: those register bits are ignored.
- The invalid plane sizes (64 x 128 cells and larger, or either size field set to 2).

## Tests

`make test` and `make test-web` check the renderer in two ways, both exact:

- Each scene's frame 1 against the emulator's picture, every pixel.
- `tests/genesis/planes_test.py` draws the scenes without their sprites, and random memory under
  each supported scroll mode and plane size, with the window on each side, on two sides and over the
  whole screen, and column scroll beside a window on either side, and compares each with
  `tools/dump/check-scene.py`'s redraw on the CPU. `tests/genesis/sprites_test.py` does the same with
  made-up sprite lists: sizes and flips, priorities (against the window too), the screen's edges, the
  limits, masking, and the list's links. Masking on the first line, which that redraw leaves out, is
  checked against a second redraw without the sprites it hides. The expected and received pictures
  are in `build/screenshots/genesis_planes` (`build/screenshots-web` for the web).
