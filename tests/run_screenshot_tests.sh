#!/bin/bash
# Captures each game's frames headless, with validation, and compares them with the approved
# screenshots in tests/approved/<game>/. A game with an emulator's reference,
# tests/reference/<game>.png, also has its frame 1 compared with it, at the tolerance in
# tests/reference/<game>.tolerance (an integer from 0 to 255, the largest channel difference
# allowed; 0, pixel-exact, without the file), except for the pixels that are white in
# tests/reference/<game>.mask.png, if it exists. Run from the repository root via `make test` (native,
# the programs in build/<game>) or `make test-web` (web, the programs in build/web/<game>, under
# Node). Ends with a summary line per game: its approved frames that match, then what failed, e.g.
#     smb3: 8/8 frames ok
#     batman: 6/8 frames ok; failed: frame 3, frame 60 (not captured)
# Exits 1 if anything failed.
#     run_screenshot_tests.sh <compare tool> <received directory> <frames, e.g. 1,2,60> native|web <game>...
set -u
compare=$1
received_root=$2
frames=$3
kind=$4
shift 4

status=0
summary=""
# fail <message> <short form for the summary>: records a failure of the current game
fail() {
    echo "FAIL $game$1" >&2
    failed="$failed${failed:+, }$2"
    status=1
}
# summarize <result>: adds the current game's summary line, with its failures
summarize() {
    summary="$summary$game: $1${failed:+; failed: $failed}"$'\n'
}

for game in "$@"; do
    failed=""
    received="$received_root/$game"
    approved="tests/approved/$game"
    rm -rf "$received"
    if [ "$kind" = web ]; then
        program=(node "build/web/$game/$game.zgal.main.js")
    else
        program=("build/$game/$game")
    fi
    if ! "${program[@]}" --capture-frames "$frames" --capture "$received" --validation; then
        fail ": capture failed" capture
        summarize "no frames compared"
        continue
    fi
    reference="tests/reference/$game.png"
    if [ -e "$reference" ]; then
        tolerance_file="tests/reference/$game.tolerance"
        tolerance=0
        [ -e "$tolerance_file" ] && tolerance=$(tr -d '[:space:]' < "$tolerance_file")
        if ! [[ "$tolerance" =~ ^[0-9]{1,3}$ ]] || [ $((10#$tolerance)) -gt 255 ]; then
            fail ": $tolerance_file isn't an integer from 0 to 255" "reference (bad tolerance)"
        elif [ ! -e "$received/1.png" ]; then
            fail ": frame 1 wasn't captured, so it can't be compared with $reference" \
                "reference (frame 1 not captured)"
        else
            tolerance=$((10#$tolerance))
            # A copy of frame 1 in its own directory, so the comparer's diff image doesn't overwrite
            # the approved comparison's and make approve-screenshots doesn't pick it up
            mkdir -p "$received/reference"
            cp "$received/1.png" "$received/reference/1.png"
            mask="tests/reference/$game.mask.png"
            [ -e "$mask" ] || mask=""
            if "$compare" "$reference" "$received/reference/1.png" "$tolerance" ${mask:+"$mask"}; then
                echo "ok   $game frame 1 against $reference (tolerance $tolerance${mask:+, masked by $mask})"
            else
                fail " frame 1 against $reference (tolerance $tolerance)" "frame 1 against the reference"
            fi
        fi
    fi
    if ! ls "$approved"/*.png > /dev/null 2>&1; then
        fail ": no approved screenshots in $approved (make approve-screenshots)" "no approved screenshots"
        summarize "no frames compared"
        continue
    fi
    for image in "$received"/*.png; do
        name=$(basename "$image")
        [ -e "$approved/$name" ] || fail ": $image has no approved version" "frame ${name%.png} (not approved)"
    done
    matched=0
    total=0
    for image in "$approved"/*.png; do
        name=$(basename "$image")
        total=$((total + 1))
        if [ ! -e "$received/$name" ]; then
            fail ": frame $name wasn't captured" "frame ${name%.png} (not captured)"
        elif "$compare" "$image" "$received/$name"; then
            echo "ok   $game frame ${name%.png}"
            matched=$((matched + 1))
        else
            fail " frame ${name%.png}" "frame ${name%.png}"
        fi
    done
    summarize "$matched/$total frames ok"
done
printf '%s' "$summary"
exit $status
