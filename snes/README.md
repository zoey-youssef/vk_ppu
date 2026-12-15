# Super Nintendo

The SNES renderer isn't written yet. Its scenes are already here, imported from the game harness's
dumps ([Importing a scene](../tools/dump/README.md#importing-a-scene)), so it has frames to match from
the start.

## Scenes

A scene is a frame of a game, whose dump is in `snes/<scene>/assets`, with the emulator's picture in
`tests/reference/<scene>.png`. `snes/games.mk` will list them once the renderer draws them.

- `dkc_jungle`: Donkey Kong Country's first jungle level, scrolling to the right, with Donkey Kong
  and a Kremling. Background mode 1, with colour math on BG2 (subtract the fixed colour, halved),
  and an HDMA gradient that writes a colour on 113 lines (`cgram-writes.bin`): the renderer must
  replay those writes line by line. `tools/dump/check-scene.py` redraws it exactly.

The dumps come from Snes9x through `gth dump`, which defines their files (the harness's
[docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/4594161ccd7c773e7d585401a7e9648130c1b240/docs/dump.md#super-nintendo)).
Snes9x rounds colour math differently from the PPU, so a renderer that follows the PPU can be a level
of 31 off its picture in fades and halved subtractions, which this scene has.
