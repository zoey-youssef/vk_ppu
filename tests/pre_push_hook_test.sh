#!/bin/bash
# Tests the pre-push hook (tools/git-hooks) without a GPU: pushes to a local bare repo from a
# scratch repo whose Makefile stands in for the real targets, with a stub vulkaninfo first on PATH.
# zgal's scripts are the real ones, from external/zgal (which has their own tests). Run via
# `make test-scripts`. Prints "PASS <case>" or "FAIL <case>" (with the reason) per case; exits 1 if
# any case fails. It deletes nothing: its scratch files (under 2 MB) stay in the system's temporary
# directory, for the system to clear.
#
# shellcheck disable=SC2319 # result takes the status of the && chain of checks before it
set -u

src=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ppu-hook-test.XXXXXX") || exit 1
failures=0

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
# No git config but the test's own
export GIT_CONFIG_NOSYSTEM=1 HOME=$tmp/home XDG_CONFIG_HOME=$tmp/home/.config
export GIT_CONFIG_GLOBAL=$HOME/.gitconfig
mkdir -p "$XDG_CONFIG_HOME"
# Submodules from local paths, which git refuses by default
git config --global protocol.file.allow always
export ZGAL_GPU_LOCK=$tmp/gpu.lock

# vulkaninfo's stand-in lists lavapipe, and a GPU unless STUB_DEVICE is "cpu"
mkdir -p "$tmp/bin"
cat > "$tmp/bin/vulkaninfo" << 'EOF'
#!/bin/sh
printf 'GPU0:\n\tdeviceType         = PHYSICAL_DEVICE_TYPE_CPU\n\tdeviceName         = llvmpipe\n'
[ "$STUB_DEVICE" = cpu ] ||
    printf 'GPU1:\n\tdeviceType         = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU\n\tdeviceName         = Apple M4\n'
EOF
chmod +x "$tmp/bin/vulkaninfo"
export STUB_DEVICE=gpu PATH=$tmp/bin:$PATH

# The submodule, and the pushing repo: its tests pass when state.txt says "good". They record the
# target, the commit tested and the submodule's content in $RECORD.
git init -q -b main "$tmp/zgal"
echo old > "$tmp/zgal/pin.txt"
git -C "$tmp/zgal" add -A
git -C "$tmp/zgal" commit -q -m old
git init -q --bare -b main "$tmp/remote.git"
git init -q -b main "$tmp/repo"
repo=$tmp/repo
cat > "$repo/Makefile" << 'EOF'
all web build/compare_screenshots:
	@test "$$(cat state.txt)" != unbuildable
test test-web:
	@echo "$@ $$(git rev-parse HEAD) $$(cat external/zgal/pin.txt)" >> "$$RECORD"
	@if [ "$$(cat state.txt)" = good ]; then echo "smb3: 8/8 frames ok"; else \
	  echo "FAIL smb3 frame 2" >&2; echo "smb3: 7/8 frames ok; failed: frame 2"; exit 1; fi
.PHONY: all web build/compare_screenshots test test-web
EOF
echo build/ > "$repo/.gitignore"
echo good > "$repo/state.txt"
git -C "$repo" submodule --quiet add "$tmp/zgal" external/zgal
git -C "$repo" add -A
git -C "$repo" commit -q -m good
good=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" remote add origin "$tmp/remote.git"
git -C "$repo" config core.hooksPath "$src/tools/git-hooks"

# push <args>: runs git push in the repo (after a cd, which keeps the path's case as typed, where
# git -C corrects it), its output in $out, its status in $status and what the
# stand-in targets saw in $RECORD
pushes=0
push() {
    pushes=$((pushes + 1))
    export RECORD=$tmp/record.$pushes
    out=$(cd "$repo" && git push -q origin "$@" 2>&1)
    status=$?
}
# fresh <state>: a new commit on good, on no branch, with that state.txt
fresh() {
    git -C "$repo" checkout -q --detach "$good"
    echo "$1" > "$repo/state.txt"
    git -C "$repo" commit -q --allow-empty -am "$1 $pushes"
    git -C "$repo" rev-parse HEAD
    git -C "$repo" checkout -q main
}
remote_sha() { git -C "$tmp/remote.git" rev-parse -q --verify "refs/heads/$1"; }
recorded() { cat "$RECORD" 2>/dev/null; }
has() { echo "$out" | grep -q -- "$1"; }
# result <case> <status of the case's checks>
result() {
    if [ "$2" -eq 0 ]; then
        echo "PASS $1"
    else
        echo "FAIL $1"
        echo "  status $status, recorded: $(recorded), output: $out"
        failures=$((failures + 1))
    fi
}

push main
[ $status -eq 0 ] && [ "$(remote_sha main)" = "$good" ] && has 'on Apple M4$' && has '^PASS test-web$' &&
    has '^  smb3: 8/8 frames ok$' && [ "$(recorded)" = "test $good old
test-web $good old" ]
result push-runs-the-tests $?

# The pushed commit is tested, not the pushing worktree's (good) files; both suites run, and the
# failing frames are named
bad=$(fresh bad)
push "$bad:refs/heads/bad"
[ $status -ne 0 ] && [ -z "$(remote_sha bad)" ] && has '^  FAIL smb3 frame 2$' &&
    has '^  smb3: 7/8 frames ok; failed: frame 2$' && has 'tests failed' &&
    [ "$(recorded)" = "test $bad old
test-web $bad old" ]
result failing-tests-block-the-push $?

push "$(fresh unbuildable):refs/heads/unbuildable"
[ $status -ne 0 ] && [ -z "$(remote_sha unbuildable)" ] && has '^FAIL build' && [ -z "$(recorded)" ]
result failing-build-blocks-the-push $?

push --no-verify "$bad:refs/heads/bad"
[ $status -eq 0 ] && [ "$(remote_sha bad)" = "$bad" ] && [ -z "$(recorded)" ]
result no-verify-skips-the-tests $?

# What git gives the hook for a push that deletes a branch
pushes=$((pushes + 1))
export RECORD=$tmp/record.$pushes
zeros=0000000000000000000000000000000000000000
out=$(cd "$repo" && echo "(delete) $zeros refs/heads/bad $bad" |
    "$src/tools/git-hooks/pre-push" origin "$tmp/remote.git" 2>&1)
status=$?
[ $status -eq 0 ] && [ -z "$(recorded)" ] && has 'only deletes refs'
result deleting-push-skips-the-tests $?

push main:refs/heads/copy
[ $status -eq 0 ] && [ "$(remote_sha copy)" = "$good" ] && [ -z "$(recorded)" ] && has 'already on origin'
result known-commit-skipped $?

# Only the tip is tested, not the failing commit below it, and once for two refs
git -C "$repo" checkout -q --detach "$good"
echo bad > "$repo/state.txt"
git -C "$repo" commit -q -am below
echo good > "$repo/state.txt"
git -C "$repo" commit -q -am tip
tip=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" checkout -q main
push "$tip:refs/heads/a" "$tip:refs/heads/b"
[ $status -eq 0 ] && [ "$(recorded)" = "test $tip old
test-web $tip old" ]
result only-the-tip-is-tested-once $?

c=$(fresh cpu)
STUB_DEVICE=cpu
push "$c:refs/heads/cpu-only"
STUB_DEVICE=gpu
[ $status -eq 0 ] && [ "$(remote_sha cpu-only)" = "$c" ] && [ -z "$(recorded)" ] &&
    has 'no GPU Vulkan device found.*skipping'
result cpu-only-skips-the-tests $?

# Each commit is tested with the zgal it pins; a pin nobody pushed blocks the push
echo new > "$tmp/zgal/pin.txt"
git -C "$tmp/zgal" commit -q -am new
git -C "$repo" checkout -q --detach "$good"
git -C "$repo/external/zgal" pull -q origin main
git -C "$repo" commit -q -am bump
bump=$(git -C "$repo" rev-parse HEAD)
push "$bump:refs/heads/bump"
[ $status -eq 0 ] && [ "$(recorded)" = "test $bump new
test-web $bump new" ]
result commit-tested-with-its-pin $?
git -C "$repo/external/zgal" commit -q --allow-empty -m unpushed
git -C "$repo" commit -q -am unpushed
push HEAD:refs/heads/unpushed
[ $status -ne 0 ] && [ -z "$(remote_sha unpushed)" ] && [ -z "$(recorded)" ] &&
    has "can't check out the submodules" && has "If zgal's commit isn't pushed, push it" &&
    has 'delete that directory' && has "couldn't run the tests"
result unpushed-pin-blocks-the-push $?
git -C "$repo" checkout -q main
git -C "$repo" submodule --quiet update

# A pre-push worktree whose directory is gone is made again
mv "$repo/.git/ppu-pre-push" "$tmp/moved-away"
push "$(fresh good):refs/heads/gone"
[ $status -eq 0 ] && [ -n "$(recorded)" ]
result missing-worktree-is-made-again $?

# Even if its registration is locked, as by an interrupted git worktree add
git -C "$repo" worktree lock "$repo/.git/ppu-pre-push"
mv "$repo/.git/ppu-pre-push" "$tmp/moved-away-locked"
push "$(fresh good):refs/heads/gone-locked"
[ $status -eq 0 ] && [ -n "$(recorded)" ]
result missing-locked-worktree-is-made-again $?

# The worktree is recognised from the repository's path typed in another case, where the filesystem
# ignores case (macOS), and from the right one again afterwards
if [ -d "$tmp/REPO" ]; then
    repo=$tmp/REPO
    push "$(fresh good):refs/heads/other-case"
    other_status=$status
    other_recorded=$(recorded)
    repo=$tmp/repo
    push "$(fresh good):refs/heads/same-case"
    [ $other_status -eq 0 ] && [ -n "$other_recorded" ] && [ $status -eq 0 ] && [ -n "$(recorded)" ]
    result path-in-another-case-is-recognised $?
else
    echo "SKIP path-in-another-case-is-recognised (the filesystem is case-sensitive)"
fi

# One that can't be checked out (here locked, as by an interrupted checkout) blocks the push
lock=$repo/.git/worktrees/$(basename "$(git -C "$repo/.git/ppu-pre-push" rev-parse --git-dir)")/index.lock
touch "$lock"
push "$(fresh good):refs/heads/locked"
[ $status -ne 0 ] && [ -z "$(remote_sha locked)" ] && [ -z "$(recorded)" ] &&
    has 'fix or delete that directory' && has "couldn't run the tests"
result unusable-worktree-blocks-the-push $?
mv "$lock" "$tmp/index.lock"

# Nor is anything checked out over changes in it
echo edited > "$repo/.git/ppu-pre-push/state.txt"
push "$(fresh good):refs/heads/changed"
[ $status -ne 0 ] && [ -z "$(recorded)" ] && has 'has uncommitted changes' &&
    [ "$(cat "$repo/.git/ppu-pre-push/state.txt")" = edited ]
result changed-worktree-blocks-the-push $?
git -C "$repo/.git/ppu-pre-push" checkout -q state.txt

# Nor over changes in its zgal, even one that has lost its .git file
zgal=$repo/.git/ppu-pre-push/external/zgal
echo edited > "$zgal/pin.txt"
push "$(fresh good):refs/heads/changed-zgal"
[ $status -ne 0 ] && [ -z "$(recorded)" ] && has 'external/zgal has uncommitted changes' &&
    [ "$(cat "$zgal/pin.txt")" = edited ]
result changed-zgal-blocks-the-push $?
mv "$zgal/.git" "$tmp/moved-zgal-git-file"
push "$(fresh good):refs/heads/broken-zgal"
[ $status -ne 0 ] && [ -z "$(recorded)" ] && has 'has files but no .git' &&
    [ "$(cat "$zgal/pin.txt")" = edited ]
result zgal-without-git-file-blocks-the-push $?
mv "$tmp/moved-zgal-git-file" "$zgal/.git"
git -C "$zgal" checkout -q pin.txt

# A checkout that is itself a submodule (as personal-site's is): the hook works there, and when its
# pre-push worktree has lost its .git file, where git finds the submodule's repository instead, the
# push is blocked and the user's uncommitted work and HEAD are left alone
plain=$repo
git init -q -b main "$tmp/site"
git -C "$tmp/site" submodule --quiet add "$tmp/remote.git" ppu
repo=$tmp/site/ppu
git -C "$repo" submodule --quiet update --init
git -C "$repo" config core.hooksPath "$src/tools/git-hooks"
push "$(fresh good):refs/heads/submodule"
[ $status -eq 0 ] && [ -n "$(recorded)" ] && [ -n "$(remote_sha submodule)" ]
result push-from-a-submodule-runs-the-tests $?
c=$(fresh good)
mv "$tmp/site/.git/modules/ppu/ppu-pre-push/.git" "$tmp/moved-git-file"
echo "uncommitted work" > "$repo/state.txt"
push "$c:refs/heads/submodule-broken"
[ $status -ne 0 ] && [ -z "$(remote_sha submodule-broken)" ] && [ -z "$(recorded)" ] &&
    [ "$(cat "$repo/state.txt")" = "uncommitted work" ] &&
    [ "$(git -C "$repo" symbolic-ref HEAD)" = refs/heads/main ] &&
    has "isn't this checkout's pre-push worktree"
result submodule-work-is-never-overwritten $?
repo=$plain

# Without zgal's scripts (an uninitialised submodule) the push is blocked, not left untested
mkdir -p "$tmp/bare/tools"
cp -R "$src/tools/git-hooks" "$tmp/bare/tools/"
git -C "$repo" config core.hooksPath "$tmp/bare/tools/git-hooks"
push "$(fresh good):refs/heads/no-submodule"
git -C "$repo" config core.hooksPath "$src/tools/git-hooks"
[ $status -ne 0 ] && [ -z "$(remote_sha no-submodule)" ] && [ -z "$(recorded)" ] && has 'git submodule update'
result missing-submodule-blocks-the-push $?

# So is it when the GPU detection can't run, which isn't a machine without a GPU
mkdir -p "$tmp/bare/external/zgal"
cp -R "$src/external/zgal/tools" "$tmp/bare/external/zgal/"
printf '#!/bin/sh\nexit 3\n' > "$tmp/bare/external/zgal/tools/gpu-detect.sh"
git -C "$repo" config core.hooksPath "$tmp/bare/tools/git-hooks"
push "$(fresh good):refs/heads/no-detect"
git -C "$repo" config core.hooksPath "$src/tools/git-hooks"
[ $status -ne 0 ] && [ -z "$(remote_sha no-detect)" ] && [ -z "$(recorded)" ] && has "couldn't look for a GPU"
result failed-detection-blocks-the-push $?

# A push waits while another run holds the GPU lock: the holder keeps it until the push says it's
# waiting (or has ended, or a minute has passed)
export ZGAL_GPU_LOCK=$tmp/held.lock
mkfifo "$tmp/release"
# until_true <command>...: waits for the command to succeed, for up to a minute
until_true() {
    local tries=0
    until "$@"; do
        [ $tries -lt 600 ] || return 1
        sleep 0.1
        tries=$((tries + 1))
    done
}
# fd 8, open for both, keeps opening and writing the fifo from blocking, whatever the holder does
exec 8<> "$tmp/release"
# shellcheck disable=SC2016 # $1 is the inner shell's
"$src/external/zgal/tools/gpu-lock.sh" sh -c 'read -r _ < "$1"' sh "$tmp/release" &
holder=$!
until_true test -s "$ZGAL_GPU_LOCK" # written once the lock is held
c=$(fresh good)
export RECORD=$tmp/record.waited
git -C "$repo" push -q origin "$c:refs/heads/waited" > "$tmp/waited.log" 2>&1 &
pushing=$!
waiting_or_ended() { grep -q 'Waiting for the GPU lock' "$tmp/waited.log" || ! kill -0 $pushing 2>/dev/null; }
until_true waiting_or_ended
before=$(recorded)
echo release >&8
wait $holder
wait $pushing
status=$?
out=$(cat "$tmp/waited.log")
[ $status -eq 0 ] && [ -z "$before" ] && [ -n "$(recorded)" ] && has 'Waiting for the GPU lock'
result push-waits-for-the-gpu-lock $?

[ $failures -eq 0 ]
