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

`Vdp` draws each line with the writes to VRAM that the game had made by then, on top of the memory the
picture started with. An animated scene has two passes before these, `AnimateMemory` and
`AnimateRegisters`, which put the game frame's memory, registers and VRAM writes in place
([Animation](#animation)). A dump drawn on its own has no such writes.

The reference for how the hardware behaves is Genesis Plus GX, whose pictures the scenes must match.

## Scenes

Listed in `genesis/games.mk`. A scene is a frame of a game, whose dump is in `genesis/<scene>/assets`,
and the frames after it, in `assets/animation`. Its program, `genesis/<scene>/<scene>.zgal`, runs the
`GenesisScene` app of `genesis/scene.zgal`: `GenesisGraph` at the picture's size, and the game's clock.
After the last frame it starts again from the first, with a visible jump.

- `musha_floor`: MUSHA's floor (660 frames, 11 seconds), plane B, falls away slab by slab. The game
  erases each of 24 slabs from the plane's map, always while the picture is being drawn, and draws it
  tumbling as sprites. Below is a ravine, plane A, whose lava glows by changing its colours. Once the
  floor has gone, the ravine scrolls by, each of its 20 columns of 16 pixels vertically at its own speed:
  those at the sides as fast as what's left of the floor, and the middle ones a tenth of that, which
  makes it look deep. The status lines at the top are the window.
- `gleylancer_asteroids`: the asteroid field that opens Gley Lancer (360 frames, 6 seconds), where two
  carriers arrive and one is shot down. The game scrolls the field, plane B, horizontally line by line,
  fastest at the top and bottom and slowest in the middle, and changes colours every frame. The status
  bar is the window.

Truxton's level is planes A and B scrolled as a whole, and the status column on the right is the
window. Its scenes are 120 frames, 2 seconds, each:

- `truxton_fortress`: flying up over the fortress.
- `truxton_base`: flying up over the base.
- `truxton_lightning`: the lightning weapon, then a bomb. The bomb's skull is the window, which the
  game flashes over the whole screen about 6 times a second.

## Animation

The scenes are animated from dumps of the games' own frames, none by hand. Between frames a game
scrolls the planes, moves its sprites, uploads their tiles, changes colours and writes new rows of the
level, all of which the dumps hold, so a frame can be checked against the emulator's picture of it.

`assets/animation` holds only what changes from frame to frame, in little-endian files that the shader
reads as they are:

| File | Contents |
|---|---|
| `blocks.bin` | The number of frames and of changing blocks of 32 bytes (32 bits each), then the blocks' numbers, through VRAM, then CRAM, then VSRAM (2056 of 16 bits, of which the first ones are used) |
| `contents.bin` | Every different 32 bytes that those blocks hold |
| `picks.bin` | For each frame, which of `contents.bin` each changing block holds (16 bits each) |
| `frames.bin` | For each frame, the 24 registers, and the first of `changes.bin` that is the frame's and the first after it that isn't (32 bits each) |
| `changes.bin` | The frames' writes to VRAM while their pictures were drawn, in the order made: the first line drawn with it, the word's number and its value (16 bits each). Without any, one that no frame uses, as ZGAL can't load an empty file |
| `info.txt` | The recording, its frames, and which frames (from 1) differ from the emulator's picture, as `frame:pixels` |

The two passes write all of a frame's blocks, registers and writes, so no frame depends on the one
drawn before.

`musha_floor` and `gleylancer_asteroids` are animated from dumps that say what each line was drawn with
(`perLine=yes`), and all their frames match the emulator's exactly. 4 of `musha_floor`'s need VRAM
writes line by line: a slab is erased while the picture is partway down it.

Truxton's dumps are from before the harness's cores logged what each line was drawn with
(`perLine=no`), and hold the memory at a frame's end. The game writes VRAM and registers while the
picture is drawn, so that isn't always what the picture was drawn with. Where a dump doesn't reproduce
its own picture, the import undoes the writes that came too late for it. 326 of the 360 frames then
match the emulator exactly. The others show memory that changed partway down the picture, which the
dumps don't hold:

- `truxton_base`: 13 frames, by 32 of the 71680 pixels at most. In 12, two sprites share a tile that
  changed between them; the other differs in the score's digits.
- `truxton_lightning`: 21 frames, by 740 pixels at most. The largest are frames where the bomb comes or
  goes, which the emulator draws with it on only some of the lines. The rest are in sprites' tiles.

To animate a scene, [import it](../tools/dump/README.md#importing-a-scene), then dump its frame again and
the ones after it, outside this repository, each into a directory named by its number, and import those:

```sh
for f in $(seq 7540 8199); do gth dump DATA_DIR RECORDING --frame $f --out DUMPS_DIR/$f; done
tools/animation/import-animation.py musha_floor DUMPS_DIR
```

The game harness's cores now dump `perLine=yes` frames, which say what was written while the picture
was drawn, so nothing is undone ([tools/dump/README.md](../tools/dump/README.md), "`gth dump`"). The
import takes up to 256 words of VRAM a frame, which `changes.bin` holds. It refuses a frame that writes
the sprite table, colours or vertical scrolls while its picture is drawn, or changes a register, but for
the ones that only run DMA.

The files grow with the number of frames: 120 of Truxton take 50 to 115 KB, the 660 of
`musha_floor` 285 KB, and the 360 of `gleylancer_asteroids`, with a scroll for every line, 268 KB.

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
- Shadow and highlight (register 12 bit 3): the planes are in shadow where neither's tile has
  priority, and the pixels in colours 14 and 15 of a sprite's palette 3 aren't drawn but make what is
  behind them a step brighter or put it in shadow.
- 320-pixel (H40) and 256-pixel (H32) pictures, 224 or 240 lines high. The scene's program gives the
  size, and its registers must agree.

## Not supported

- Changes to registers, colours, vertical scrolls or the sprite table partway through a frame: the whole
  frame uses one set of values. Only some frames of `truxton_lightning`'s animation need more
  ([Animation](#animation)). VRAM writes partway through are drawn only in animations.
- The display turned off, the left column blanked, reduced colours (register 0 bit 2 clear),
  interlace, mode 4 (Master System) and 128 KB of VRAM: those register bits are ignored.
- The invalid plane sizes (64 x 128 cells and larger, or either size field set to 2).

## Tests

`make test` and `make test-web` check the renderer in three ways, all exact, on the
[Sega CD's scenes](../segacd/README.md) too, which it also draws:

- Each scene's frame 1 against the emulator's picture, every pixel.
- `tests/genesis/planes_test.py` draws the scenes without their sprites, and random memory under
  each supported scroll mode and plane size, with the window on each side, on two sides and over the
  whole screen, column scroll beside a window on either side, and shadows, and compares each with
  `tools/dump/check-scene.py`'s redraw on the CPU. `tests/genesis/sprites_test.py` does the same with
  made-up sprite lists: sizes and flips, priorities (against the window too), shadow and highlight, the
  screen's edges, the limits, masking, and the list's links. Masking on the first line, which that
  redraw leaves out, is checked against a second redraw without the sprites it hides. The expected and
  received pictures are in `build/screenshots/genesis_planes` (`build/screenshots-web` for the web).
- `tests/genesis/animation_test.py` draws made-up animations of random memory, whose frames differ in
  colours, scrolls and registers and write all over VRAM while they are drawn, then frames of each
  scene's animation: some after it starts again, and up to 24 that write VRAM while they are drawn. It
  compares each with the same redraw of the memory and writes that `assets/animation` holds for it.

`make test-tools` tests `import-animation.py` on made-up dumps.
