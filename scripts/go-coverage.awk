# -coverpkg repeats each source range across packages. Count it once if any test hit it.
NR == 1 && /^mode: / { next }
{
    statements[$1] = $2
    if ($3 > 0) hit[$1] = 1
}
END {
    for (block in statements) {
        total += statements[block]
        if (hit[block]) covered += statements[block]
    }
    if (!total) exit 1
    printf "Go statement coverage: %d/%d (%.2f%%)\n", covered, total, 100 * covered / total
    exit (100 * covered >= 80 * total) ? 0 : 1
}
