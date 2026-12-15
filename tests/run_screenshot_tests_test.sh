#!/bin/bash
# Tests run_screenshot_tests.sh's summary and exit code without a GPU: stand-in games "capture"
# text files named like frames, and cmp stands in for the comparer. Run via `make test-scripts`.
# Prints "PASS <case>" or "FAIL <case>" (with the output) per case; exits 1 if any case fails.
set -u

script=$(cd "$(dirname "$0")" && pwd)/run_screenshot_tests.sh
tmp=$(mktemp -d "${TMPDIR:-/tmp}/screenshot-tests.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cd "$tmp" || exit 1
failures=0

# The comparer: exact, or anything under a tolerance or with a mask
cat > compare << 'EOF'
#!/bin/sh
[ "${3:-0}" != 0 ] || [ -e "${4:-}" ] || cmp -s "$1" "$2"
EOF
chmod +x compare

# game <name> <approved frames> <captured frames>: a game capturing those frames, each frame's
# content its number. "N!" is a captured frame N whose content differs.
game() {
    mkdir -p "build/$1" "tests/approved/$1" tests/reference
    for frame in $2; do echo "$frame" > "tests/approved/$1/$frame.png"; done
    cat > "build/$1/$1" << EOF
#!/bin/sh
# --capture-frames <frames> --capture <directory> --validation
mkdir -p "\$4"
for frame in $3; do echo "\$frame" > "\$4/\${frame%!}.png"; done
EOF
    chmod +x "build/$1/$1"
}

# check <case> <expected status> <expected summary> <game>...
check() {
    local name=$1 expected_status=$2 expected=$3 out status
    shift 3
    out=$("$script" ./compare received 1,2 native "$@" 2> errors)
    status=$?
    if [ $status -eq "$expected_status" ] && [ "$(echo "$out" | tail -n $#)" = "$expected" ]; then
        echo "PASS $name"
    else
        echo "FAIL $name"
        echo "  status $status, output: $out, errors: $(cat errors)"
        failures=$((failures + 1))
    fi
}

game good "1 2" "1 2"
check all-ok 0 "good: 2/2 frames ok" good

game differs "1 2" "1 2!"
check failures-listed-per-game 1 "good: 2/2 frames ok
differs: 1/2 frames ok; failed: frame 2" good differs
check a-later-pass-keeps-the-failure 1 "differs: 1/2 frames ok; failed: frame 2
good: 2/2 frames ok" differs good

game missing "1 2" "1"
check frame-not-captured 1 "missing: 1/2 frames ok; failed: frame 2 (not captured)" missing

game extra "1" "1 2"
check frame-not-approved 1 "extra: 1/1 frames ok; failed: frame 2 (not approved)" extra

game unapproved "" "1"
check nothing-approved 1 "unapproved: no frames compared; failed: no approved screenshots" unapproved

game crash "1" "1"
printf '#!/bin/sh\nexit 3\n' > build/crash/crash
check capture-fails 1 "crash: no frames compared; failed: capture" crash

game reference "1 2" "1 2"
echo other > tests/reference/reference.png
check reference-differs 1 "reference: 2/2 frames ok; failed: frame 1 against the reference" reference
touch tests/reference/reference.mask.png
check reference-masked 0 "reference: 2/2 frames ok" reference
rm tests/reference/reference.mask.png
echo 4 > tests/reference/reference.tolerance
check reference-within-tolerance 0 "reference: 2/2 frames ok" reference
echo 256 > tests/reference/reference.tolerance
check bad-tolerance 1 "reference: 2/2 frames ok; failed: reference (bad tolerance)" reference

[ $failures -eq 0 ]
