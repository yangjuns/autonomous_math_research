/* Exact finite check for docs/DEPTH_SEVEN.md. Use the Lean C wrapper.
   A row stores the true signed literals, two bits per variable.
   Through level five at most 15 labels occur on the selected rows. */
extern int printf(const char *, ...);
typedef struct {
    int n;
    unsigned row[8];
} Rows;
typedef unsigned U;
static long fourth_cases, fifth_cases, prefixes, exceptional, full_cases, uncovered;
static int start, stride = 1, index_number;
/* For the unique exceptional prefix the four new labels after renaming
   are in 0..7. Store their joint result keyed by the third answers too. */
static signed char memo[16 * 4096];
static int t[16];
static int ok(Rows *r) {
    // A pair cannot meet every row. Choose a literal of the first row,
    // then intersect the rows it misses for a possible second literal.
    for (U z = r->row[0]; z; z &= z - 1) {
        U x = z & -z, y = ~(3u << (__builtin_ctz(x) & ~1));
        for (int j = 1; j < r->n && y; j++)
            if (!(r->row[j] & x))
                y &= r->row[j];
        if (y)
            return 0;
    }
    return 1;
}
/* At query five, both branches of a split are available for the
   avoidance test. Neither sign is forced on this row. */
static int answers(Rows *r, U *v, int i, int splits) {
    if (i == r->n)
        return 1;
    for (int a = 0; a < 2; a++) {
        r->row[i] |= v[i] << a;
        int k = ok(r) && answers(r, v, i + 1, splits);
        r->row[i] ^= v[i] << a;
        if (k)
            return 1;
    }
    return splits > 0 && answers(r, v, i + 1, splits - 1);
}
/* Every next label off this path, plus one canonical fresh label. */
static int fifth(Rows *r, U *v, int i, int m) {
    if (i == r->n) {
        fifth_cases++;
        int k = (23 - m - 2 * r->n) / 2;
        return m + 2 * r->n <= 23 && answers(r, v, 0, k);
    }
    for (int j = 0; j <= m; j++)
        if (!(r->row[i] & (3u << (2 * j)))) {
            v[i] = 1u << (2 * j);
            if (!fifth(r, v, i + 1, m + (j == m)))
                return 0;
        }
    return 1;
}
/* Query four splits must instead retain both rows explicitly since
   the two children can have different fifth queries. */
static int fourth_answers(Rows *r, U *v, int m, int s, int i) {
    if (i == 4) {
        U z[8];
        return fifth(r, z, 0, m);
    }
    for (int a = 0; a < 2; a++) {
        r->row[i] |= v[i] << a;
        int k = ok(r) && fourth_answers(r, v, m, s, i + 1);
        r->row[i] ^= v[i] << a;
        if (k)
            return 1;
    }
    if (s) {
        r->row[r->n++] = r->row[i] | v[i];
        r->row[i] |= v[i] << 1;
        int k = fourth_answers(r, v, m, s - 1, i + 1);
        r->row[i] ^= v[i] << 1;
        r->n--;
        if (k)
            return 1;
    }
    return 0;
}
static int fourth(Rows *r, U *v, int i, int m) {
    if (i == 4) {
        fourth_cases++;
        return fourth_answers(r, v, m, (11 - m) / 3, 0);
    }
    for (int j = 0; j <= m; j++)
        if (!(r->row[i] & (3u << (2 * j)))) {
            v[i] = 1u << (2 * j);
            if (!fourth(r, v, i + 1, m + (j == m)))
                return 0;
        }
    return 1;
}
static Rows init(int mask) {
    Rows r = {4, {0}};
    for (int i = 0; i < 4; i++)
        r.row[i] = (1u << (i / 2)) | (1u << (2 * t[2 + i / 2] + i % 2)) |
                   (1u << (2 * t[4 + i] + ((mask >> i) & 1)));
    return r;
}
/* Fallback: inspect all eight fourth labels before picking the rows. */
static int special(int i, int m) {
    if (i == 16) {
        full_cases++;
        for (int mask = 0; mask < 16; mask++) {
            Rows r = init(mask);
            if (!ok(&r))
                continue;
            U z[8];
            int key = mask, d = 4, rename[12] = {0, 1, 2, 3};
            for (int j = 0; j < 4; j++) {
                int a = t[8 + 2 * j + ((mask >> j) & 1)];
                if (a >= 4 && !rename[a])
                    rename[a] = d++;
                key = 8 * key + rename[a];
                z[j] = 1u << (2 * rename[a]);
            }
            if (!memo[key])
                memo[key] = fourth_answers(&r, z, d, (11 - d) / 3, 0) ? 1 : -1;
            if (memo[key] > 0)
                return 1;
        }
        if (!uncovered++) {
            for (int j = 1; j <= 15; j++)
                printf("%d ", t[j]);
            printf("\n");
        }
        return 0;
    }
    int blocked = 0;
    for (int j = i / 2; j; j /= 2)
        blocked |= 1 << t[j];
    int k = 1;
    for (int h = 0; h <= m; h++)
        if (!(blocked >> h & 1)) {
            t[i] = h;
            k &= special(i + 1, m + (h == m));
        }
    return k;
}
static int check(int m) {
    for (int mask = 0; mask < 16; mask++) {
        Rows r = init(mask);
        U z[8];
        if (ok(&r) && fourth(&r, z, 0, m))
            return 1;
    }
    return 0;
}
static void enumerate(int i, int m) {
    if (i == 8) {
        if (index_number++ % stride != start)
            return;
        prefixes++;
        if (!check(m)) {
            int expected[] = {0, 0, 1, 1, 2, 3, 3, 2};
            for (int j = 1; j <= 7; j++)
                if (t[j] != expected[j]) {
                    uncovered++;
                    return;
                }
            exceptional++;
            special(8, m);
        }
        return;
    }
    int blocked = 0;
    for (int j = i / 2; j; j /= 2)
        blocked |= 1 << t[j];
    for (int k = 0; k <= m; k++)
        if (!(blocked >> k & 1)) {
            t[i] = k;
            enumerate(i + 1, m + (k == m));
        }
}
extern int atoi(const char *);
int main(int argc, char **argv) {
    if (argc == 3) {
        start = atoi(argv[1]);
        stride = atoi(argv[2]);
        if (stride < 1 || stride > 67 || start < 0 || start >= stride)
            return 2;
    } else if (argc != 1)
        return 2;
    enumerate(1, 0);
    printf("%ld %ld %ld %ld %ld %ld\n", prefixes, exceptional, fourth_cases, full_cases,
           fifth_cases, uncovered);
    return index_number != 67 || uncovered ||
           (stride == 1 && (exceptional != 1 || full_cases != 21147));
}
