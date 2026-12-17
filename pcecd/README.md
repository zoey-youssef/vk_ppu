# PC Engine CD

The PC Engine's CD-ROM² add-ons (the TurboGrafx-CD) bring a disc, more RAM and sound, but no video
hardware: a CD game draws with the console's own two chips. So these scenes run the PC Engine's
renderer, `PceScene` of `pce/scene.zgal`, and [pce/README.md](../pce/README.md) says how it works, what
it supports, how animations are stored and how both are tested. What the disc adds is room for art,
such as long animated cut scenes.

## Scenes

Listed in `pcecd/games.mk`. Each is a run of a game's frames in a row, from a harness recording, and
starts again from the first. Every frame matches the emulator's picture exactly.

| Scene | Frames | What it shows |
|---|---|---|
| `windsofthunder_army` | 950 (16 seconds) | The intro of Winds of Thunder: a pan down a tower in the clouds to the army at its foot. It ends in a fade to black, then starts again |

- The army's picture is taller than the 512 lines of the tile map, so the pan draws its upper part
  with sprites, which move with the background.

The game writes VRAM while the picture is drawn, nearly always its copy of the sprite table, which the
VDC takes after the picture. So the dumps have writes in mid-picture, but none of them shows.

## Adding a scene

1. Import a dump of its first frame, then those of the frames after it
   ([Importing a scene](../tools/dump/README.md#importing-a-scene),
   [Animation](../pce/README.md#animation)). Dumps of a PC Engine CD game go in `pcecd/`.
2. Copy another scene's program as `pcecd/<scene>/<scene>.zgal`, with the new name.
3. Add the scene to `pcecd/games.mk`. The tests then take it too, once its frames are approved
   (`make approve-screenshots`).

`PceScene` draws pictures 256 pixels wide (`width` in the dump's `info.txt`), as every scene so far has.
A game with another dot clock, such as the 7.16 MHz one's 352 pixels, needs the width made a setting of
the app and of `tests/pce/animation_test.py` first.
