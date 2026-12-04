#!/bin/dash
# Compare exact output files. No command substitution: it would lose newlines.
set -eu
if [ "$#" -ne 3 ]; then
    printf 'Usage: compare-output.sh STREAM ACTUAL EXPECTED\n' >&2
    exit 2
fi
stream=$1
actual=$2
expected=$3
if cmp -s -- "$actual" "$expected"; then
    exit 0
fi
if [ ! -s "$actual" ]; then
    printf 'Your program produced no %s.\n' "$stream"
elif [ ! -s "$expected" ]; then
    printf 'Your program produced %s when no output was expected.\n' "$stream"
else
    printf 'Your %s differs from the expected output.\n' "$stream"
fi
LC_ALL=C tr -d '[:space:]' < "$actual" > "$actual.compact"
LC_ALL=C tr -d '[:space:]' < "$expected" > "$actual.expected-compact"
whitespace=0
if cmp -s -- "$actual.compact" "$actual.expected-compact"; then
    whitespace=1
    printf 'Whitespace differs (spaces shown as ·, tabs as \\t).\n'
fi
printf 'Differences (- your output, + expected output):\n'
# Read the entire diff while showing a bounded excerpt. Preserve GNU diff's
# "No newline at end of file" annotation, including on otherwise equal lines.
status=0
diff -a -u -- "$actual" "$expected" > "$actual.diff" || status=$?
if [ "$status" -gt 1 ]; then
    exit "$status"
fi
awk -v whitespace="$whitespace" 'NR > 2 {
    count++
    if (count <= 40) {
        if (whitespace && $0 ~ /^[ +\-]/) {
            prefix = substr($0, 1, 1)
            text = substr($0, 2)
            gsub(/ /, "·", text)
            gsub(/\t/, "\\t", text)
            $0 = prefix text
        }
        if (length($0) > 240) print substr($0, 1, 240) " ... [line truncated]"
        else print
    }
} END { if (count > 40) print "... [remaining differences omitted]" }' "$actual.diff"
exit 1
