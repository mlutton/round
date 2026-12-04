#!/bin/sh
# The one command that says "this change is sound". Run it before handing work off; the hosted
# job runs the same file and nothing else. No arguments (any argument prints a usage line and
# exits 3); run it from anywhere.
#
# Stages, in order, stopping at the first that fails:
#   imports  tests/by_value/test_every_import_resolves.py alone: every module under treadle/
#            imports, and every import written inside a function resolves
#   core     tests/by_value/test_the_core_has_no_effects.py alone
#   tests    python3 -m unittest discover -s tests/by_value (the whole suite; it runs the two
#            above again, which is accepted)
# Each prints "<stage>: passed" or "<stage>: failed" (a failed stage's own output goes to
# standard error), then a last line "check: passed" or "check: failed: <stage>".
# Each runs in a subshell under `ulimit -f 200000` and `ulimit -v 4000000`, and under `timeout`.
# Needs only Python 3.11 or later (PYTHON overrides python3), sh and coreutils; no network.
#
# A test stage that ran no tests (no "Ran N tests" line, or N of 0) fails: Python 3.11's unittest
# exits 0 after running nothing, for example when a test file is renamed.
#
# Time budget: the whole suite takes about 20 seconds locally (as of 2026-12-04); the budget is
# 300 seconds per stage, for a slow hosted runner.
#
# Exit codes:
#   0  every stage passed
#   1  a stage failed (the last line names it)
#   2  the check could not run (a limit cannot be set, Python is under 3.11, no timeout); one
#      line says why
#   3  an argument was given

BUDGET_SECONDS=300
FILE_BLOCKS=200000
ADDRESS_KB=4000000

if [ "$#" -gt 0 ]; then
    echo "usage: ./checks/all.sh   (no arguments)" >&2
    exit 3
fi

PYTHON=${PYTHON:-python3}
root=$(cd "$(dirname "$0")/.." && pwd) || { echo "check: could not run: cannot find the repository root"; exit 2; }
cd "$root" || { echo "check: could not run: cannot enter $root"; exit 2; }

if ! "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    echo "check: could not run: $PYTHON is missing or is older than Python 3.11"
    exit 2
fi
command -v timeout >/dev/null 2>&1 || { echo "check: could not run: timeout is not installed"; exit 2; }
(ulimit -f "$FILE_BLOCKS" && ulimit -v "$ADDRESS_KB") 2>/dev/null || {
    echo "check: could not run: the file-size or address-space limit cannot be set, because this shell's own limit is lower; raise it or start a shell without it"
    exit 2
}

output=$(mktemp) || { echo "check: could not run: cannot make a temporary file"; exit 2; }
trap 'rm -f "$output"' EXIT

stage() {
    name=$1
    shift
    (
        ulimit -f "$FILE_BLOCKS" && ulimit -v "$ADDRESS_KB" || exit 125
        exec timeout "$BUDGET_SECONDS" "$PYTHON" -m unittest "$@"
    ) >"$output" 2>&1
    code=$?
    ran=$(sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in .*/\1/p' "$output" | tail -n 1)
    if [ "$code" -eq 0 ] && [ "${ran:-0}" -gt 0 ]; then
        echo "$name: passed"
        return 0
    fi
    echo "$name: failed"
    cat "$output" >&2
    if [ "$code" -eq 0 ]; then
        echo "check: failed: $name (no tests ran)"
    elif [ "$code" -eq 124 ]; then
        echo "check: failed: $name (timed out after $BUDGET_SECONDS seconds)"
    else
        echo "check: failed: $name"
    fi
    exit 1
}

stage imports discover -s tests/by_value -p test_every_import_resolves.py
stage core discover -s tests/by_value -p test_the_core_has_no_effects.py
stage tests discover -s tests/by_value
echo "check: passed"
