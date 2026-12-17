# ppu

Retro picture processing units as Vulkan compute pipelines, written in ZGAL (zgal, the
`external/zgal` submodule). The NES, the Genesis and Sega CD, the PC Engine and PC Engine
CD, and the SNES.

## Build and test

    git submodule update --init --recursive
    make                  # the native games
    make web              # the web (WebGPU) builds; needs Node 24 and npm
    make test             # native screenshot tests, with validation (incl. sync)
    make test-web         # the web builds' screenshot tests, under Node
    make test-tools       # dump and animation tool tests (Racket, Python 3)
    make test-scripts     # tests of the comparer, test scripts and pre-push hook (no GPU)

CI (`.github/workflows/ci.yml`, `test.yml`) runs these on every pushed commit, plus the dump
checks in `tools/dump` (see its README). CI has no GPU: the [pre-push hook](README.md#pre-push-hook)
runs `make test` and `make test-web` on the Mac's.

## Rules

- The gpgx path (`tools/dump/gpgx-frame/` and `tools/dump/genesis-savestate.rkt`) is frozen: do
  not extend it. New dump needs go to the game harness's `gth dump`.

## Docs

- [README.md](README.md): layout, building and running, screenshot tests and references, CI
- [nes/README.md](nes/README.md): the NES PPU, its games and what it supports
- [genesis/README.md](genesis/README.md): the Genesis VDP, its scenes, what it supports and its tests
- [segacd/README.md](segacd/README.md): the Sega CD's scenes, which the Genesis VDP draws, and how to add one
- [pce/README.md](pce/README.md): the PC Engine's VDC and VCE, its scenes, what it supports and its tests
- [snes/README.md](snes/README.md): the SNES PPU, its scenes, what it supports and its tests
- [pcecd/README.md](pcecd/README.md): the PC Engine CD's scenes, which use the PC Engine's renderer, and
  how to add one
- [tools/dump/README.md](tools/dump/README.md): which tool dumps which system, checking and
  importing a scene from the harness, and ROM licensing
- [tools/dump/genesis.md](tools/dump/genesis.md): the savestate and gpgx-frame dump tools and their files
- [The harness's docs/dump.md](https://github.com/zoey-youssef/game-transformer-harness/blob/08321646315d4a54afbdbc4589bded9c6d3152c0/docs/dump.md):
  defines the Genesis, Sega CD, PC Engine and SNES dump formats (every file, field and `info.txt` key)
