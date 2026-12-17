/* Finite path-cover calculation for docs/DEPTH_FOUR.md.
   The Lean toolchain ships a C compiler without system development headers. */
extern int printf(const char *, ...);

enum { LEAVES = 16, LABELS = 15, PAIRS = 2 * LABELS * (LABELS - 1) };
static int label[LEAVES];  /* Heap indices 1..15. */
static unsigned long counts[LABELS + 1][3];

/* Exact search for a hitting set. Branch on every bit of the smallest
   unhit mask. Each recursive call selects one previously unused path. */
static int hit(const unsigned *edges, int n, unsigned chosen, int budget) {
    unsigned best = 0;
    int size = LEAVES + 1;
    for (int i = 0; i < n; ++i) {
        if (edges[i] & chosen) continue;
        int k = __builtin_popcount(edges[i]);
        if (k == 0) return 0;
        if (k < size) {
            size = k;
            best = edges[i];
        }
    }
    if (!best) return 1;
    if (!budget) return 0;
    for (unsigned e = best; e; e &= e - 1) {
        if (hit(edges, n, chosen | (e & -e), budget - 1)) return 1;
    }
    return 0;
}

static void classify(int m) {
    /* Bit i is set when path i makes the indexed literal true. */
    unsigned occurs[2 * (LABELS + 1)] = {0};
    for (int i = 0; i < LEAVES; ++i) {
        for (int node = LEAVES + i; node > 1; node /= 2) {
            int v = label[node / 2];
            occurs[2 * v + node % 2] |= 1u << i;
        }
    }
    /* For each pair on distinct variables, hit a path avoiding both. */
    unsigned edges[PAIRS];
    int n = 0;
    for (int a = 2; a < 2 * (m + 1); ++a) {
        for (int b = 2 * (a / 2 + 1); b < 2 * (m + 1); ++b) {
            edges[n++] = ((1u << LEAVES) - 1) & ~(occurs[a] | occurs[b]);
        }
    }
    if (hit(edges, n, 0, 4)) ++counts[m][0];
    else if (m <= 8 && hit(edges, n, 0, 5)) ++counts[m][1];
    else ++counts[m][2];
}

/* First occurrences are numbered consecutively in breadth-first order.
   A label may recur off its path. Ancestor labels are forbidden. */
static void enumerate(int node, int m) {
    if (node == LEAVES) {
        classify(m);
        return;
    }
    unsigned blocked = 0;
    for (int i = node / 2; i; i /= 2) blocked |= 1u << label[i];
    for (int v = 1; v <= m + 1; ++v) {
        if (blocked & (1u << v)) continue;
        label[node] = v;
        enumerate(node + 1, v > m ? v : m);
    }
}

int main(void) {
    enumerate(1, 0);
    unsigned long total = 0, exceptions = 0;
    printf("labels  at-most-four  five  uncovered\n");
    for (int m = 4; m <= LABELS; ++m) {
        printf("%6d %13lu %5lu %10lu\n", m, counts[m][0], counts[m][1], counts[m][2]);
        total += counts[m][0] + counts[m][1] + counts[m][2];
        exceptions += counts[m][2];
    }
    printf("Total %lu, uncovered %lu\n", total, exceptions);
    return total != 8806531 || exceptions != 0;
}
