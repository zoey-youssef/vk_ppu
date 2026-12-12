#!/bin/bash
# Builds a commit and runs its screenshot tests, native and web, in the checkout's pre-push
# worktree, for the pre-push hook beside it (the "Pre-push hook" section of README.md). Callers hold
# the GPU lock (zgal's tools/gpu-lock.sh).
#   test-commit.sh <git common dir> <commit> <device name> <zgal's tools directory>
#
# Exits 1 if the build or a test fails, 2 if the worktree or its submodules can't be set up. A
# worktree whose directory is gone is made again; one that's there but can't be checked out is left
# alone, for the user to look at.
set -u

if [ $# -ne 4 ]; then
    echo "usage: $0 <git common dir> <commit> <device name> <zgal's tools directory>" >&2
    exit 2
fi
common=$1 commit=$2 device=$3 zgal_tools=$4
worktree=$common/ppu-pre-push

if [ -e "$worktree" ]; then
    git -C "$worktree" checkout -q --detach --force "$commit"
else
    # -f: the path may still be registered, if the directory was deleted by hand
    git --git-dir="$common" worktree add -q -f --detach "$worktree" "$commit"
fi || {
    echo "pre-push: can't check out $commit into $worktree; fix or delete that directory, then push again"
    exit 2
}
cd "$worktree" || exit 2
# The zgal the commit pins, which zgal's remote must have
git submodule --quiet update --init --recursive --force || {
    echo "pre-push: can't check out the submodules $commit pins (is zgal's commit pushed?)"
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
