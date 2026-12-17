# Sega CD

The Sega CD (Mega-CD) adds a disc drive, a second 68000, memory and a graphics chip to the Genesis,
but no video output of its own: the Genesis's VDP draws every pixel. So its scenes use the Genesis's
renderer as it is, [genesis/genesis.zgal](../genesis/genesis.zgal), and the app in
[genesis/scene.zgal](../genesis/scene.zgal). [genesis/README.md](../genesis/README.md) says how it
works, what it supports and what `assets/animation` holds.

## The graphics chip

The chip scales and rotates pictures. It draws them into the CD unit's own memory (word RAM), and the
game copies the result to VRAM as ordinary tiles, which planes or sprites then show. A dump of VRAM
thus already holds what the chip drew, and an animation holds each new size or angle as changed tiles.

The chip itself isn't emulated here. The renderer shows what it drew in the game's own frames, so a
scene can't turn or scale anything differently.

## Scenes

Listed in `segacd/games.mk`, and laid out as [the Genesis's](../genesis/README.md#scenes) are. After the
last frame a scene starts again from the first.

- `roboaleste_river`: the first demo of Robo Aleste's attract mode (257 frames, 4 seconds). Hovercraft
  come down over a river. They are sprites, whose tiles the graphics chip draws again every 3 frames,
  from twice their size down to their own. The river and its banks are plane A, whose rows the game
  draws as the level scrolls. When the scene starts again the water's waves run on, but the rocks and
  banks jump. The game has shadow/highlight on, but it shows nowhere, as all of plane A has priority.
- `roboaleste_rain`: the second demo (295 frames, 5 seconds). Robots swing flails and a snake of red
  machines crosses the screen, in the rain. The rain is plane A, over the field, which is plane B. The
  smoke of what is shot is sprites in shadow/highlight's two colours, which brighten and darken what is
  behind them. The frames are those between two flashes of the game's lightning, which light the whole
  screen. When the scene starts again all of it jumps. The graphics chip draws nothing in it.

Every frame matches the emulator's picture exactly.

## Adding a scene

With a recording in [the game harness](https://github.com/zoey-youssef/game-transformer-harness), and
the frames to show, dump them outside this repository and import them:

```sh
for f in $(seq 18651 18907); do gth dump DATA_DIR RECORDING --frame $f --out DUMPS_DIR/$f; done
tools/dump/check-scene.py DUMPS_DIR/18651
tools/dump/import-scene.py DUMPS_DIR/18651 roboaleste_river
tools/animation/import-animation.py roboaleste_river DUMPS_DIR
```

Then add its program, `segacd/<scene>/<scene>.zgal`, a copy of another scene's with its own name and
description, and its name to `segacd/games.mk`. [Importing a
scene](../tools/dump/README.md#importing-a-scene) has the details. The import leaves out the dump's
`wordram.bin` and `asic.bin`, the CD unit's memory.

## Tests

`make test` and `make test-web` test these scenes as they do the Genesis's
([genesis/README.md](../genesis/README.md#tests)): frame 1 against the emulator's picture, the planes
without the sprites, and frames of the animation, all exact.
