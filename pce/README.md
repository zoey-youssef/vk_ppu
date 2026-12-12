# PC Engine

The PC Engine's (TurboGrafx-16's) video hardware, `pce/pce.zgal`, is a compute shader that draws a
frame from the memories of its two chips: the VDC (HuC6270), which makes the picture from 64 KB of
VRAM, and the VCE (HuC6260), which holds the 512 colours. They're loaded from dumps in the layout
the game harness's [docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/b76a84043ec22ec8ca4ad40bee3135d7127b3618/docs/dump.md)
defines.

It takes two compute passes, neither with shared memory:

1. `SelectLineSprites`, one invocation a line, finds the first 16 columns of sprite pixels on its line
   in the sprite attribute table (SAT).
2. `Vdc`, one invocation a pixel, draws the background and the line's sprites, and keeps whichever is
   in front.

Both use their line's row of `registers.bin`, which holds the scroll and the settings the line was
drawn with.

The reference for how the hardware behaves is Beetle PCE Fast, whose pictures the scenes must match.
Its colours are already sRGB, so they're stored in the picture as they are.

## Scenes

Listed in `pce/games.mk`. A scene is one frame of a game, so it doesn't move. Its program,
`pce/<scene>/<scene>.zgal`, runs `PceGraph` at its picture's width, on the dumps in
`pce/<scene>/assets`.

- `gunhed_fortress`, `gunhed_towers`: Gunhed's levels, whose scenery is the background.
- `gunhed_boss`: a Gunhed boss. It's made of sprites over an empty background.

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
  registers for the whole frame (`perLine=no`), so only made-up cases test changes between lines.
- The display's width (HDW). A display narrower than the picture is centred in it, and the border's
  colour surrounds the display.
- Pictures 242 lines high, of the width the scene's program gives: 256 pixels at the 5.37 MHz dot
  clock. At 7.16 MHz it's 352 in Beetle PCE Fast, and so in `gth dump`'s dumps, but 341 in Mesen's;
  at 10.74 MHz it's 512. Those widths are tested only with made-up cases.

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

`make test` and `make test-web` check every pixel of the pictures, against the emulator and a redraw
on the CPU:

- Each scene's frame 1 against the emulator's picture (`tests/reference/<scene>.png`).
- `tests/pce/background_test.py` draws the scenes without their sprites, and random memory under each
  tile map size, with scrolls that change every line, lines with layers off, and several display
  widths, and compares each with `tools/dump/check-scene.py`'s redraw on the CPU. The expected and
  received pictures are in `build/screenshots/pce_background` (`build/screenshots-web` for the web).
- `tests/pce/sprites_test.py` does the same for made-up sprite tables: every size and flip, priorities,
  the display's edges, a line's limit, all 64 sprites, cells past VRAM, lines with layers off, and
  other display widths.
