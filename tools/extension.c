/* Search all extensions of a signed two-clause core by up to two clauses.
   Input columns are sorted by core incidence, with first occurrence positive.
   Built with leanc, which does not require system development headers. */
extern int printf(const char *, ...);
extern int scanf(const char *, ...);
typedef unsigned Mask;
typedef struct { Mask vars, neg; } Clause;
enum { MAX = 13 };
static int width, n, size[1 << MAX], best_b, best_h;
static Clause core[4], winner[2];
static unsigned long supports, trials;

/* Any three surviving variables from one clause must be hit. Once no
   variables are shared by wide clauses, the remaining costs add. */
static int fixed(const Clause *f, int count, Mask used) {
    Mask seen = 0, shared = 0, choice = 0, common = ~0u;
    int sum = 0, active = 0, largest = 0;
    for (int i = 0; i < count; ++i) {
        Mask c = f[i].vars & ~used;
        if (size[c] <= 2) continue;
        ++active;
        common &= c;
        if (size[c] - 2 > largest) largest = size[c] - 2;
        if (seen & c) choice = c;
        shared |= seen & c;
        seen |= c;
        sum += size[c] - 2;
    }
    if (!shared) return sum;
    if (active == 2) {
        int cost = sum - size[shared];
        return cost > largest ? cost : largest;
    }
    /* An element shared by every active clause can replace any pick. */
    if (common) return 1 + fixed(f, count, used | (common & -common));
    /* Take shared variables first, then private ones to complete a triple.
       Private choices within the same clause are interchangeable. */
    Mask options = choice & shared;
    int best = sum;
    for (int i = 0; i < 3; ++i) {
        int last = !options;
        if (last) options = choice & ~shared;
        Mask bit = options & -options;
        options ^= bit;
        int v = 1 + fixed(f, count, used | bit);
        if (v < best) best = v;
        if (last || best == largest) break;
    }
    return best;
}

/* A query with only one polarity can be delayed to the end of its
   falsifying subtree. Only mixed queries need explicit branching. */
static int fits(const Clause *f, int count, int budget, int known_fixed) {
    Mask pos = 0, neg = 0;
    for (int i = 0; i < count; ++i) {
        if (size[f[i].vars] > budget + 2) return 0;
        pos |= f[i].vars & ~f[i].neg;
        neg |= f[i].neg;
    }
    if (count <= 1 || (count == 2 && (pos & neg))) return 1;
    for (Mask both = pos & neg; both; both &= both - 1) {
        Mask bit = both & -both;
        int ok = 1;
        for (int ans = 0; ans <= 1 && ok; ++ans) {
            Clause next[4];
            int m = 0;
            for (int i = 0; i < count; ++i) {
                if ((f[i].vars & bit) && (!!(f[i].neg & bit) != ans)) continue;
                Mask rest = f[i].vars & ~bit;
                if (size[rest] > 2)
                    next[m++] = (Clause){rest, f[i].neg & rest};
            }
            ok = fits(next, m, budget - 1, -1);
        }
        if (ok) return 1;
    }
    return (known_fixed >= 0 ? known_fixed : fixed(f, count, 0)) <= budget;
}

static void evaluate(Mask x, Mask y, int base) {
    ++supports;
    core[2] = (Clause){x, 0};
    core[3] = (Clause){y, 0};
    int count = y ? 4 : 3;
    int lower = size[x] - 2 > base ? size[x] - 2 : base;
    int b = fixed(core, count, 0);
    if (b * best_h <= best_b * lower) return;
    Mask old = core[0].vars | core[1].vars;
    Mask sx = x & old, sy = y & (old | x);
    for (Mask a = sx;; a = (a - 1) & sx) {
        core[2].neg = a;
        for (Mask d = sy;; d = (d - 1) & sy) {
            core[3].neg = d;
            ++trials;
            int h = (b * best_h - 1) / best_b;
            if (h > b) h = b;
            if (fits(core, count, h, b)) {
                while (h > lower && fits(core, count, h - 1, b)) --h;
                best_b = b;
                best_h = h;
                winner[0] = core[2];
                winner[1] = core[3];
                if (h == lower) return;
            }
            if (!d) break;
        }
        if (!a) break;
    }
}

/* Within each class of identical core columns assign nondecreasing
   membership codes in the two added supports. Signs are enumerated later. */
static int classes[MAX];
static void extend(int at, int minimum, Mask x, Mask y, int base) {
    if (size[x] > width || size[y] > width || size[x] + n - at < 3 ||
        size[x] + n - at < size[y]) return;
    if (at == n) {
        if (!y || size[y] >= 3) evaluate(x, y, base);
        return;
    }
    for (int k = minimum; k <= 3; ++k) {
        Mask bit = 1u << at;
        int start = at + 1 < n && classes[at] == classes[at+1] ? k : 0;
        extend(at + 1, start, x | (k & 1 ? bit : 0),
               y | (k & 2 ? bit : 0), base);
    }
}

int main(void) {
    Mask a, b, neg;
    if (scanf("%d%d%u%u%u", &width, &n, &a, &b, &neg) != 5 ||
        n < 3 || n > MAX || width < 3 || width > 6 ||
        (a | b) >= (1u << n) || (neg & ~(a & b))) return 1;
    for (int i = 1; i < (1 << n); ++i) size[i] = 1 + size[i & (i-1)];
    if (size[a] < 3 || size[b] < 3 || size[a] > width || size[b] > width)
        return 1;
    core[0].vars = a;
    core[1] = (Clause){b, neg};
    for (int i = 0; i < n; ++i)
        classes[i] = ((a >> i) & 1) + 2*((b >> i) & 1) + 4*((neg >> i) & 1);
    best_b = fixed(core, 2, 0);
    best_h = best_b;
    while (best_h > 1 && fits(core, 2, best_h - 1, best_b)) --best_h;
    extend(0, 0, 0, 0, best_h);
    printf("%d %d %u %u %u %u %lu %lu\n", best_b, best_h,
           winner[0].vars, winner[0].neg, winner[1].vars, winner[1].neg,
           supports, trials);
    return 0;
}
