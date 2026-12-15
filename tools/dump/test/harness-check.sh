#!/bin/sh
# Dumps ppu's test ROMs with the game harness's `gth dump --rom` on its pinned cores, and checks
# the dumps (see ../README.md, "Checking `gth dump`").
#
#   GTH=/path/to/gth GTH_DATA=/path/to/data tools/dump/test/harness-check.sh [work-dir]
#
# GTH_DATA is a harness data directory with genesis_plus_gx, mednafen_pce_fast and snes9x fetched
# (`gth cores fetch DATA`, or gth-fetch-cores.py for those three only). Needs Racket, ca65/ld65 (cc65)
# and python3. The ROMs and dumps go to work-dir (default: a new temporary directory, removed on
# success).
set -eu

: "${GTH:?set GTH to the gth executable of the game harness}"
: "${GTH_DATA:?set GTH_DATA to a harness data directory with the cores fetched}"
here="$(cd "$(dirname "$0")" && pwd)"
if [ $# -ge 1 ]; then
  work=$1
  mkdir -p "$work"
  keep=1
else
  work=$(mktemp -d "${TMPDIR:-/tmp}/harness-dump-check.XXXXXX")
  keep=0
fi

fail() { echo "$0: $*" >&2; exit 1; }
# dump ROM CORE FRAMES OUT
dump() {
  if ! "$GTH" dump "$GTH_DATA" --rom "$1" --core "$2" --frames "$3" --out "$4" >"$4.log" 2>&1; then
    cat "$4.log" >&2
    fail "gth dump of $1 at frame $3 failed"
  fi
}

# The docs link to the harness's docs at the commit CI pins, which define the formats checked here.
root="$here/../../.."
pin=$(sed -n 's/^ *HARNESS_SHA: *//p' "$root/.github/workflows/test.yml")
links=$(cd "$root" && cat CLAUDE.md tools/dump/README.md tools/dump/genesis.md |
  grep -o 'game-transformer-harness/blob/[^/]*' | sort -u)
[ "$links" = "game-transformer-harness/blob/$pin" ] ||
  fail "the docs' harness links aren't all at HARNESS_SHA ($pin): $links"

racket "$here/genesis-test-rom.rkt" "$work/genesis-test.md"
racket "$here/genesis-test-rom.rkt" --animated "$work/genesis-animated.md"
# pce_rom NAME [ca65 options]
pce_rom() {
  name=$1
  shift
  ca65 "$@" -o "$work/$name.o" "$here/pce-test.s"
  ld65 -C "$here/pce-test.cfg" -o "$work/$name.pce" "$work/$name.o"
}
pce_rom pce-test
pce_rom pce-split -D COLOUR
pce_rom pce-plain -D COLOUR -D NO_SPLIT
ca65 -o "$work/snes-test.o" "$here/snes-test.s"
ld65 -C "$here/snes-test.cfg" -o "$work/snes-test.sfc" "$work/snes-test.o"

# The Genesis ROM writes its patterns over its first frames (all written by frame 15), then loops.
dump "$work/genesis-test.md" genesis_plus_gx 30 "$work/genesis"
python3 -I "$here/check.py" gth-genesis "$work/genesis"

# The animated ROM changes CRAM entry 1 every frame, so two frames' dumps must differ there, and
# each screenshot must use its own frame's colours (check.py).
for n in 30 31; do
  dump "$work/genesis-animated.md" genesis_plus_gx $n "$work/animated-$n"
  python3 -I "$here/check.py" gth-genesis "$work/animated-$n"
done
! cmp -s "$work/animated-30/cram.bin" "$work/animated-31/cram.bin" ||
  fail "the animated ROM's CRAM is the same at frames 30 and 31"

# PC Engine: frame 10, as for Mesen (check.sh); gth dump sets pce_fast's framing itself. Frames
# 10 to 18 cover both of pce_fast's line-100 timings of the raster handler's BYR write, and the
# palette writes that change a colour or don't (check.py).
dump "$work/pce-test.pce" mednafen_pce_fast 10 "$work/pce"
python3 -I "$here/check.py" gth-pce "$work/pce"
for n in 11 12 13 14 15 16 17 18; do
  dump "$work/pce-test.pce" mednafen_pce_fast $n "$work/pce-$n"
  python3 -I "$here/check.py" gth-pce "$work/pce-$n"
done

# Super Nintendo: frames 10 and 11, as the harness's tests/test_snes_core.py does, and 60. Frame 1 is
# in forced blank throughout, so the core logs no line and the dump is perLine=no.
for n in 10 11 60; do
  dump "$work/snes-test.sfc" snes9x $n "$work/snes-$n"
  python3 -I "$here/check.py" gth-snes "$work/snes-$n"
done
dump "$work/snes-test.sfc" snes9x 1 "$work/snes-1"
grep -qx 'perLine=no' "$work/snes-1/info.txt" ||
  fail "the SNES ROM's frame 1, in forced blank throughout, isn't perLine=no"

# The checks must catch a screenshot from another frame: the PC Engine and SNES checkerboards move
# every frame, and the animated ROM's colour changes.
rm -rf "$work/pce-mixed" "$work/animated-mixed"
cp -r "$work/pce" "$work/pce-mixed"
cp "$work/pce-13/screenshot.png" "$work/pce-mixed/"
if python3 -I "$here/check.py" gth-pce "$work/pce-mixed" >/dev/null 2>&1; then
  fail "check.py gth-pce passed a frame-13 screenshot with frame-10 memory"
fi
rm -rf "$work/snes-mixed"
cp -r "$work/snes-10" "$work/snes-mixed"
cp "$work/snes-11/screenshot.png" "$work/snes-mixed/"
if python3 -I "$here/check.py" gth-snes "$work/snes-mixed" >/dev/null 2>&1; then
  fail "check.py gth-snes passed a frame-11 screenshot with frame-10 memory"
fi
cp -r "$work/animated-31" "$work/animated-mixed"
cp "$work/animated-30/screenshot.png" "$work/animated-mixed/"
if python3 -I "$here/check.py" gth-genesis "$work/animated-mixed" >/dev/null 2>&1; then
  fail "check.py gth-genesis passed a frame-30 screenshot with frame-31 memory"
fi

# They must catch a dump in another format version, and one that gives none.
rm -rf "$work/genesis-version"
cp -r "$work/genesis" "$work/genesis-version"
for edit in 's/^formatVersion=.*/formatVersion=0/' '/^formatVersion=/d'; do
  sed "$edit" "$work/genesis/info.txt" >"$work/genesis-version/info.txt"
  if python3 -I "$here/check.py" gth-genesis "$work/genesis-version" >/dev/null 2>&1; then
    fail "check.py gth-genesis passed a dump with another formatVersion ($edit)"
  fi
done

# check-scene.py must redraw frames exactly (exit 0), the raster split included, since the dumps
# say what each line was drawn with; report a frame whose memory isn't what was drawn (1: another
# frame's screenshot) and refuse what it doesn't draw (2: the PC Engine ROM's grayscale).
for rom in pce-split pce-plain; do
  dump "$work/$rom.pce" mednafen_pce_fast 10 "$work/$rom"
done
rm -rf "$work/split-mixed"
cp -r "$work/pce-split" "$work/split-mixed"
dump "$work/pce-split.pce" mednafen_pce_fast 13 "$work/split-13"
cp "$work/split-13/screenshot.png" "$work/split-mixed/"
redraws() {
  status=0
  python3 -I "$here/../check-scene.py" "$work/$1" || status=$?
  [ $status = "$2" ] || fail "check-scene.py exited with $status, not $2, on $1"
}
for frame in genesis animated-30 animated-31 pce-plain pce-split; do redraws $frame 0; done
for frame in animated-mixed split-mixed; do redraws $frame 1; done
redraws pce 2

[ $keep = 1 ] || rm -rf "$work"
echo "all harness dump checks passed"
