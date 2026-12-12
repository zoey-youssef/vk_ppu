#!/bin/bash
# Builds a commit and runs its screenshot tests, native and web, in the checkout's pre-push
# worktree, for the pre-push hook beside it (the "Pre-push hook" section of README.md). Callers hold
# the GPU lock (zgal's tools/gpu-lock.sh).
#   test-commit.sh <git common dir> <commit> <device name> <zgal's tools directory>
#
# Exits 1 if the build or a test fails, 2 if the worktree or its submodules can't be set up. A
# worktree whose directory is gone is made again. One that's there is only used if it's this
# checkout's pre-push worktree, without uncommitted changes; anything else is left alone, for the
# user to look at. Nothing is checked out by force.
set -u

if [ $# -ne 4 ]; then
    echo "usage: $0 <git common dir> <commit> <device name> <zgal's tools directory>" >&2
    exit 2
fi
common=$1 commit=$2 device=$3 zgal_tools=$4
worktree=$common/ppu-pre-push

# unchanged <directory>: whether the checkout there has no uncommitted changes (to tracked files;
# its submodules are checked separately, as they may be at another commit's pin)
unchanged() {
    local changes
    changes=$(git -C "$1" status --porcelain --untracked-files=no --ignore-submodules=all) || return 1
    [ -z "$changes" ] || { echo "pre-push: $1 has uncommitted changes"; return 1; }
}
# usable: whether the existing directory is the pre-push worktree, unchanged. Without its .git file,
# git would search upwards and use the repository around it, whose files, when that is a submodule
# (core.worktree), are the user's own: so the directory must be its worktree's top, and that a
# linked worktree of this repository. -ef compares the directories, not their names, which can differ
# in case on macOS.
usable() {
    local top its_common git_dir
    top=$(git -C "$worktree" rev-parse --show-toplevel) &&
        its_common=$(cd "$worktree" && cd "$(git rev-parse --git-common-dir)" && pwd -P) &&
        git_dir=$(cd "$worktree" && cd "$(git rev-parse --git-dir)" && pwd -P) || return 1
    if ! [ "$top" -ef "$worktree" ] || ! [ "$its_common" -ef "$common" ] ||
        [ "$git_dir" -ef "$its_common" ]; then
        echo "pre-push: $worktree isn't this checkout's pre-push worktree"
        return 1
    fi
    unchanged "$worktree" || return 1
    # git submodule update would write over the files of a zgal that has lost its .git file
    local zgal=$worktree/external/zgal
    if [ -e "$zgal/.git" ]; then
        unchanged "$zgal"
    elif [ -n "$(ls -A "$zgal" 2>/dev/null)" ]; then
        echo "pre-push: $zgal has files but no .git"
        return 1
    fi
}

if [ -e "$worktree" ]; then
    usable && git -C "$worktree" checkout -q --detach "$commit"
else
    # -f: the path may still be registered, if the directory was deleted by hand; twice, as a
    # worktree add killed partway leaves the registration locked
    git --git-dir="$common" worktree add -q -f -f --detach "$worktree" "$commit"
fi || {
    echo "pre-push: can't check out $commit into $worktree; fix or delete that directory, then push again"
    exit 2
}
cd "$worktree" || exit 2
# The zgal the commit pins, which zgal's remote must have
git submodule --quiet update --init --recursive || {
    echo "pre-push: can't check out the submodules $commit pins in $worktree"
    echo "  If zgal's commit isn't pushed, push it; otherwise fix or delete that directory. Then push again"
    exit 2
}

echo "pre-push: testing $(git log --format='%h %s' -1 "$commit" | cut -c1-72) on $device"
echo "  in $worktree (logs in build/logs)"
# The build first, in parallel; the tests then run one at a time, as they share the GPU
jobs=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)
"$zgal_tools/run-test.sh" build build/logs/build.log -- \
    make -j"$jobs" all web build/compare_screenshots || exit 1
status=0
for target in test test-web; do
    "$zgal_tools/run-test.sh" "$target" "build/logs/$target.log" -- make "$target" || status=1
    # The frames that failed, and each game's summary (tests/run_screenshot_tests.sh)
    grep -E '^FAIL |^[^ ]+: ([0-9]+/[0-9]+ frames ok|no frames compared)' "build/logs/$target.log" |
        sed 's/^/  /'
done
exit $status
