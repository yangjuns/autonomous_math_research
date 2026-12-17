# A sharp bound on the first rejecting modulus for number partitioning

**Research note · Lean 4.19.0**\
[Proofs and definitions](Main.lean) · [Statement audit](AUDIT.md)

Consider a list of nonnegative integer weights totaling $2T$, each strictly below $T$. If no subset sums to $T$, some modulus strictly between $T/2$ and $T$ detects this. The bound $T-1$ on the first rejecting modulus is sharp for infinitely many targets, even with distinct positive weights. We classify every finite group of moduli for two families of infeasible instances. One example needs exactly four moduli from $1$ through $1024$ to detect infeasibility with a shared witness test.

## What a group tests

A finite list $D$ of positive moduli **passes** if a single subset has sum $s$ satisfying $s\bmod d=T\bmod d$ for every $d$ in $D$. Different groups may use different subsets. Write $L$ for the least common multiple of the group, with $L=1$ for the empty group. The group passes precisely when $L$ divides some attainable absolute deviation $|s-T|$. Indeed each congruence is equivalent to divisibility of the deviation, and the least common multiple captures simultaneous divisibility.

For any passing group on any list totaling $2T$, the complement of a witness has sum $2T-s$, hence the same absolute deviation. The two witnesses together support both choices for every item. Thus a passing group considered alone cannot force inclusion or exclusion of any single item before any choices have been fixed.

## A universal bound on the first rejection

**Theorem.** Let a list of nonnegative integers have sum $2T$, with every entry strictly less than $T$. If no subset sums to $T$, some integer $d$ with $T/2<d<T$ rejects. In particular the first rejecting positive modulus is at most $T-1$. Repetitions are allowed.

Suppose instead that every modulus in this open interval passes. Every integer $0<s<T/2$ is attainable. Indeed, take $d=T-s$. The absolute difference between a passing sum and $T$ is a positive multiple of $d$ at most $T$, so it must equal $d$. Either the subset or its complement sums to $s$. Zero is attainable as well.

An entry $a>T/2$ would now give a solution by adjoining it to a subset summing to $T-a<a$. Hence every entry is at most $T/2$. For each entry $a$ every integer in $[0,a)$ is therefore attainable. This last property implies that every sum from zero through the total is attainable. To see this, remove one largest entry $a$. The property persists because witnesses for sums below $a$ cannot use this entry. By induction the remaining list realizes every sum up to its total. In the original list a requested sum below $a$ is already available, and for any larger or equal sum just use $a$ and realize the difference. The empty list starts the induction. This gives the forbidden sum $T$.

## A family with first failure one below the target

For every nonnegative integer $k$, set $R=6\cdot 2^k$ and $T=R+2$.
Begin with the block $4,3,2$, prepend $6\cdot 2^i$ for $i=0,\ldots,k-1$ in that order,
then prepend $R+1$ to the resulting block. The $k+4$ weights are distinct, lie in
$[2,T-1]$, and sum to $2T$.

**Theorem.** The target is unattainable. A group of moduli has a common witness exactly
when its least common multiple lies in $[1,T-2]\cup\{T\}$. In particular the first
rejecting modulus is $T-1$.

**Proof.** Before the final prepending, the block has sum $R+3$ and its attainable sums are
$\{0\}\cup[2,R+1]\cup\{R+3\}$. At $k=0$, this follows by listing the eight sublists.
Prepending $R$ takes the union of this set with its translate by $R$. The two intervals
join at consecutive integers $R+1,R+2$, giving the formula with $2R$ in place of $R$.
Prepending the final $R+1$ instead yields the absolute deviations
$[1,R]\cup\{R+2\}$ from $T$. This excludes zero. Every positive divisor of a
listed deviation is listed as well, since $R+1$ does not divide $R+2$.
A group passes precisely when its least common multiple divides some deviation.

## A second family with a gap in the passing moduli

For $k\ge 0$ let $R=2^k$, $T=5R+1$. Use $k$ small weights $2^i$ for $0\le i<k$ and three large weights $2R+1,3R+1,4R+1$. The $k+3$ weights are distinct, positive and below $T$, with total $2T$.

**Theorem.** The target is unattainable. A group passes exactly when

$$
L\in [1,3R]\cup[4R+2,5R+1].
$$

In particular the first rejecting modulus is $3R+1$, and larger moduli can pass again.

**Proof.** The small weights alone give exactly $[0,R-1]$, by successive doubling. Adding exactly one large weight gives three consecutive intervals whose union is $[2R+1,5R]$. The cases of two and three large weights reflect these two sets of sums about $T$ by complementation. The absolute deviations therefore form exactly the two intervals in the theorem, excluding zero.

Every positive divisor of such a deviation belongs to the same union. Indeed a divisor above $3R$ cannot have a multiple of order at least two below or equal to $5R+1$. Conversely, if $L$ belongs to the union, $T-L$ is attainable and supplies a witness.

**Group size.** Suppose $1\le d\le B$ for each modulus, with $B\ge1$. Every group of at most $n$ moduli passes whenever $B^n\le3R$, because $L$ is at most the product of the moduli. For $k=32$ and $B=1024$ this covers every group of size at most three. The four moduli $1021,1022,1023,1024$ have least common multiple outside the passing intervals and reject. Thus four is minimal for this instance and bound.

## Context and limits

[Gent and Walsh (IJCAI 1997, §§9.1–9.2)](https://ijcai.org/proceedings/1997/201) use modular arithmetic to prune search for subset sum and number partitioning. [Aavani, Mitchell and Ternovska (2013, §3, Lemma 2 and Proposition 2)](https://arxiv.org/pdf/1104.1479v3#page=7) combine congruences on shared Boolean variables using the least common multiple. Their [§6.2](https://arxiv.org/pdf/1104.1479v3#page=16) discusses detecting infeasibility and forced values from individual modular constraints. We ask which groups of congruences admit a common subset on two explicit families of infeasible instances. Our classification concerns the feasibility of each group in isolation. It leaves open what a solver can infer by sharing information across groups.

The statements concern exact modular feasibility. They give no running-time lower bound for subset sum and do not resolve P versus NP. We make no priority claim.
