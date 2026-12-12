# ppu

Retro picture processing units as Vulkan compute pipelines, written in ZGAL (zgal, the
`external/zgal` submodule). NES today; SNES support is still planned.

## Build and test

    git submodule update --init --recursive
    make                  # the native games
    make web              # the web (WebGPU) builds; needs Node 24 and npm
    make test             # native screenshot tests, with validation (incl. sync)
    make test-web         # the web builds' screenshot tests, under Node
    make test-tools       # dump tool tests (Racket, Python 3)
    make test-scripts     # the test scripts' own tests (no GPU)

CI (`.github/workflows/ci.yml`, `test.yml`) runs these on every pushed commit, plus the dump
checks in `tools/dump` (see its README).

## Rules

- The gpgx path (`tools/dump/gpgx-frame/` and `tools/dump/genesis-savestate.rkt`) is frozen: do
  not extend it. New dump needs go to the game harness's `gth dump`.

## Docs

- [README.md](README.md): layout, building and running, screenshot tests and references, CI
- [nes/README.md](nes/README.md): the NES PPU, its games and what it supports
- [tools/dump/README.md](tools/dump/README.md): which tool dumps which system, checking and
  importing a scene from the harness, and ROM licensing
- [tools/dump/genesis.md](tools/dump/genesis.md): Genesis and Sega CD dump formats
