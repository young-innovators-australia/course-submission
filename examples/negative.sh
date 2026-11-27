#!/bin/sh
# Check that a negative number is doubled correctly.
set -eu
actual=$(printf '%s\n' -7 | python3 double.py)
if [ "$actual" != "-14" ]; then
    printf 'For input -7, expected -14 but received %s\n' "$actual" >&2
    exit 1
fi
