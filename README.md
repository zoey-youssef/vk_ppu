# Vulkan PPU

Implementation of retro picture processing units (the NES, the Genesis and the PC Engine, both with their CD games, and the SNES) implemented as Vulkan compute pipelines.

Everything is written in ZGAL, the shader and render graph language of [zgal](https://github.com/zoey-youssef/zgal), my Vulkan library (a submodule in `external/zgal`): each system's PPU and each game's program (`<game>/<game>.zgal`, or `<system>/<scene>/<scene>.zgal`), whose C++ and shaders the build generates. There's no C++ of its own.

# Systems

Each system's PPU is its own (`<system>/<system>.zgal`), with a README of how it works and what it
supports. The CD systems have none: the Genesis's and the PC Engine's draw their scenes. The PPUs import
what they share from `common/ppu.zgal`: showing the picture on the screen (`Show`), storing a colour
into the picture (`pictureColor`, `rgb565Color`) and the game's clock (`gameFrameDue`,
`clockAfterFrame`).

- [NES](nes/README.md): `smb3`, `batman`
- [Genesis](genesis/README.md): `musha_floor`, `gleylancer_asteroids`, `truxton_fortress`,
  `truxton_base`, `truxton_lightning`
- [Sega CD](segacd/README.md), drawn by the Genesis's PPU: `roboaleste_river`, `roboaleste_rain`
- [PC Engine](pce/README.md): `gunhed_fortress`, `gunhed_towers`, `gunhed_boss`
- [PC Engine CD](pcecd/README.md), drawn by the PC Engine's PPU: `windsofthunder_army`,
  `windsofthunder_serpent`
- [SNES](snes/README.md): `dkc_jungle`, `fzero_mute_city`

# Building and running

The games' memory dumps, taken from an emulator, are in `<game>/assets` (each system's README lists its files). Each system lists its games in `<system>/games.mk` (`GAMES += ...`), which the Makefile includes, and a new game's dumps in `<game>/assets` are committed like these (`.gitignore` ignores other `.bin` files). Building needs what zgal does (the Vulkan SDK, `glslc`, GLFW, GLM and Racket 8). The tools that take new dumps are in [`tools/dump`](tools/dump/README.md).

Genesis, Sega CD, PC Engine, PC Engine CD and SNES scenes, one frame each from the game harness, go
in `<system>/<scene>/assets` (`genesis/`, `segacd/`, `pce/`, `pcecd/`, `snes/`), with the emulator's
picture in `tests/reference/<scene>.png`:
[Importing a scene](tools/dump/README.md#importing-a-scene). The scene's program goes beside its
`assets`, as `<system>/<scene>/<scene>.zgal`, and `<system>/games.mk` lists the scene's name. They are
animated from the frames after theirs: Animation, for the
[Genesis and Sega CD](genesis/README.md#animation), the
[PC Engine and PC Engine CD](pce/README.md#animation) and the [SNES](snes/README.md#animation).

    make                       # builds every game, as build/<game>/<game>
    build/smb3/smb3            # in a window (--help for the options)
    make test                  # captures frames 1 to 120 headless, with validation (incl. sync),
                               # and compares them with tests/approved
    make approve-screenshots   # accepts the last run's frames
    make test-tools            # tests the dump and animation tools (tools/, Racket and Python 3)
    make test-scripts          # tests the comparer, test scripts and pre-push hook (no GPU)

`make test` and `make test-web` end with a line per game, such as `smb3: 8/8 frames ok`, which names
any frames that failed. Before those, the Genesis planes, sprites and animation tests and the PC
Engine's and the SNES's background, sprites and animation tests print their own
([genesis/README.md](genesis/README.md#tests), [pce/README.md](pce/README.md#tests),
[snes/README.md](snes/README.md#tests)).

The games also run on the web (WebGPU), from TypeScript and WGSL the same ZGAL compiles to. That
needs Node 24 and npm as well, and the first `make web` downloads the wasi-sdk zgal pins into
`external/zgal/.cache` (unless `WASI_SDK_PATH` names one).

    make web                   # builds every game, in build/web/<game>
    python3 -m http.server -d build/web/smb3   # then open http://localhost:8000/smb3.zgal.html
    node build/web/smb3/smb3.zgal.main.js --frames 60 --capture smb3.png   # headless, under Node
    make test-web              # captures the same frames under Node and compares them with
                               # tests/approved

A game can also be checked against the emulator its dumps came from: when
`tests/reference/<game>.png` (the emulator's picture of the dumped moment) exists, `make test` and
`make test-web` also compare frame 1 with it. The comparison is pixel-exact unless
`tests/reference/<game>.tolerance` gives the largest channel difference allowed (an integer from 0
to 255). A mismatch fails the test and writes the difference to
`build/screenshots/<game>/reference/1.png.diff.png` (`build/screenshots-web` for the web), which
`make approve-screenshots` leaves alone. Games without a reference (the NES games) skip the check.

# CI

GitHub Actions (`.github/workflows/ci.yml`) checks every pushed commit, not only the tip: the
commits a working branch has beyond `main`, or those a push to `main` brings (at most the newest
20). Each one is built on Ubuntu 24.04 with clang++, then runs `make test` (natively, on lavapipe,
Mesa's software Vulkan driver, with validation including synchronization validation) and `make
test-web` (under Node with Dawn, also on lavapipe), and gets a `test` commit status. The same job
tests the screenshot comparer, the test scripts and the pre-push hook
(`make test-scripts`) and the dump tools:
`make test-tools`, and the Mesen dump check (`tools/dump/test/check.sh`, run with Mesen 2's Linux
release and cc65 from apt; see
[tools/dump/README.md](tools/dump/README.md#checking-the-script) to run it locally). Commits from
before the check existed skip it. The runner's setup and the commit listing are zgal's
actions (`external/zgal/.github/actions`), taken from the zgal commit the pushed commit pins, so
every commit is checked with the same setup. A failing check uploads its captured frames and their
differences as an artifact, and a failing dump check its work directory (the test ROMs, the dumps and the files the check generates).

The setup caches the Vulkan SDK, ccache and npm's downloads. GitHub scopes caches per branch: a
branch restores only its own caches or the default branch's, and what it saves never reaches `main`.

The test jobs build and run the commits' code, so they get a read-only token and no checkout
persists its credentials (a build could plant a program that a later step runs with a token).
Two jobs that check nothing out post the statuses instead: `pending` marks each commit's `test`
check pending, and `statuses`, after every test job, posts each commit's outcome from its job's
conclusion in the run's jobs API (matched by the name `test / test <sha>`), linked to that job.
Success and failure post as they are; a cancelled, timed-out, missing or unreadable job posts
`error`, so no commit stays pending.

CI tests the pinned zgal. A canary (`.github/workflows/canary.yml`, weekly or by hand with
`gh workflow run canary.yml`) runs the same tests on `main` against zgal's newest commit,
to catch breakage before the pin is bumped; nothing depends on it.

## Pre-push hook

CI has only lavapipe, so `tools/git-hooks/pre-push` runs the screenshot tests of each pushed ref's
tip on the machine's GPU (MoltenVK on the Mac, and Dawn on Metal for the web builds). Install it once
per checkout, for all its worktrees:

    git config core.hooksPath tools/git-hooks

It builds the pushed commit, then runs `make test` and `make test-web`, printing each one's result
and each game's summary (`smb3: 8/8 frames ok`); any failure blocks the push. `git push --no-verify`
skips it. It skips with a notice a push that only deletes refs, commits the remote already has, and a
machine without a GPU (zgal's `tools/gpu-detect.sh`). If it can't look for one, or the `external/zgal`
submodule isn't checked out, it blocks the push rather than skip the tests.

It tests the pushed commit, not the pushing worktree's files, in the checkout's own worktree
`.git/ppu-pre-push`, with the zgal the commit pins (which must be pushed). That worktree is kept
between pushes so builds are incremental; the first push sets it up, downloading zgal and wasi-sdk.
Its `build/logs` hold the full output, and `build/screenshots` and `build/screenshots-web` the
captured frames. The hook checks nothing out by force: if that worktree has uncommitted changes or
can't be checked out (e.g. after an interrupted push), it blocks the push and names the directory to
fix or delete.

It holds the machine-wide GPU lock while it builds and tests (zgal's `tools/gpu-lock.sh`, which
zgal's own pre-push hook takes too), so pushes from either repository take turns. Running `make test`
by hand doesn't take the lock.

# Screenshots

![Super Mario Bros. 3](tests/approved/smb3/1.png)
![Batman](tests/approved/batman/120.png)
