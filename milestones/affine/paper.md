# A weighted error bound for affine certificates of binary orthogonality

*Lean Complexity Notes · Research note · AI-assisted · No peer review*

## Question

How many mistakes must a short list of affine tests make when used to recognize pairs of orthogonal binary vectors? A false positive may be accepted by many tests. We keep track of that multiplicity separately from the number of distinct false positives.

## Model and theorem

Let $n$ be a nonnegative integer, $V=\mathbb F_2^n$ and $N=2^n$. The input is an ordered pair $(x,y)$ in $V^2$. Its sign is $s(x,y)=(-1)^{x\cdot y}$, with the inner product taken modulo two. The desired answer is acceptance exactly on positive pairs.

A certificate specifies a **fixed** subset $K$ of $V$ containing zero, with $[y+z\in K]=[y\in K]$ for every $z\in K$ and every $y\in V$. We use this translation-invariance definition of a binary subspace throughout. The certificate also specifies arbitrary functions $a:V\to V$ and $u:V\to\{0,1\}$. It accepts when $u(x)=1$ and $a(x)+y\in K$. Thus the translate and the decision to use it may both depend on $x$. The subspace may differ across certificates.

For a list of $k$ certificates, let $m(x,y)$ be the number of accepting entries, counting repetitions. Accept the pair if $m(x,y)>0$. Let $F$ count positive pairs missed and $G$ count negative pairs accepted. Each erroneous pair is counted once in its respective total.

**Theorem.** Let $D$ be any nonnegative integer such that $m(x,y)\le D$ whenever $s(x,y)=-1$. No cap is imposed on positive pairs. Then

$$
N^2+N\le 2(kN+F+DG).
$$

## Proof

For a single certificate put $B(x)=\sum_{y\in K}s(x,y)$. If every sign on $K$ is positive, $B(x)$ is nonnegative. Otherwise choose $z\in K$ with negative sign. Translation by $z$ preserves $K$ and reverses every sign, so $B(x)=0$.

An inactive certificate has signed sum zero at $x$. An active certificate has signed sum $s(x,a(x))B(x)$ by translation. In either case the sum is at most $B(x)$. Exchange the order of summation to obtain

$$
\sum_x B(x)=\sum_{y\in K}\sum_x s(x,y)=N.
$$

Indeed the inner sum is $N$ for the zero vector and zero otherwise. On splitting by one coordinate, the two contributions cancel if the corresponding bit of $y$ is one and double if it is zero. This also proves that $\sum_{x,y}(1+s(x,y))=N^2+N$.

Summing the single-certificate bound over the list gives $\sum_{x,y}s(x,y)m(x,y)\le kN$. Write $f$ and $g$ for the indicators of a miss and a false positive. Pointwise we have

$$
1+s\le 2(sm+f+Dg).
$$

On positive pairs, either $m\ge 1$ or $f=1$. On negative pairs with $m=0$ both sides vanish. On the remaining negative pairs the right side is $2(D-m)\ge0$. Summation proves the theorem.

The argument concerns lists of the specified affine tests. It gives no bound for general decision algorithms or for tests allowed to choose a new subspace after reading $x$. We make no claim of priority.
