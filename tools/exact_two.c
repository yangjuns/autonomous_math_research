/* Search up to five binary gates for weight exactly two on four bits.
   All signals are represented modulo NOT with bit 15 zero. */
extern int printf(const char *, ...);
extern int atoi(const char *);
static unsigned signal[10] = {0x5555,0x3333,0x0f0f,0x00ff};
static unsigned long long counter[6];
static unsigned goal;
static int branch, stride, first;

static int search(int n) {
    for (int i=0; i<n; ++i) for (int j=0; j<i; ++j) {
        unsigned a=signal[i], b=signal[j];
        unsigned outputs[5]={a&b,a&~b,~a&b,a|b,a^b};
        for (int op=0;op<5;op++) {
            if (n==4 && first++ % stride != branch) continue;
            unsigned t=outputs[op];
            if (!t) continue;
            int old=0;
            for (int k=0;k<n;k++) old |= (signal[k]==t);
            if (old) continue;
            signal[n]=t;
            ++counter[n-4];
            if (t==goal) return 1;
            if (n<7) {
                if (search(n+1)) return 1;
            } else {
                /* In a minimum five-gate solution the last gate must use
                   gate four. All outputs that ignore it were tested earlier. */
                for (int k=0;k<n;k++) {
                    unsigned x=signal[k];
                    if ((x&t)==goal || (x&~t)==goal || (~x&t)==goal ||
                        (x|t)==goal || (x^t)==goal) {
                        signal[8]=goal;
                        return 1;
                    }
                }
            }
        }
    }
    return 0;
}

int main(int argc,char **argv) {
    if (argc!=3) return 2;
    branch=atoi(argv[1]); stride=atoi(argv[2]);
    if (stride<1 || stride>30 || branch<0 || branch>=stride) return 2;
    for (unsigned i=0;i<16;i++)
        if (__builtin_popcount(i)==2) goal |= 1u<<i;
    int found=search(4);
    if (found) {
        for (int i=0;i<10;i++) printf("%x ",signal[i]);
        printf("\n");
        return 1;
    }
    for (int i=0;i<4;i++) printf("%llu ",counter[i]);
    printf("\n");
    return first!=30;
}
