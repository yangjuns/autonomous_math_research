import ProjectionDecode

/- Counting the legal codewords of a fixed ordered CNF, step 4 of
   docs/PROJECTION_ENCODING.md. The enumeration need only cover the
   image. No decidable equality of functions is required. -/
namespace ProjectionDecode

variable {n w : Nat}
variable {α β : Type}

private theorem cover_bound (xs ys : List α) (nd : xs.Nodup)
    (incl : ∀ x ∈ xs, x ∈ ys) : xs.length ≤ ys.length := by
  induction xs generalizing ys with
  | nil => simp
  | cons a xs ih =>
    obtain ⟨s,t,rfl⟩ := List.append_of_mem (incl a (by simp))
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp nd
    have sub : ∀ x ∈ xs, x ∈ s ++ t := by
      intro x hx
      have h := incl x (List.mem_cons_of_mem _ hx)
      simp only [List.mem_append, List.mem_cons] at h ⊢
      rcases h with h | rfl | h
      · exact .inl h
      · exact (fresh hx).elim
      · exact .inr h
    have := ih _ rest sub
    simp only [List.length_append, List.length_cons] at *
    omega

private def pairs (xs : List α) (ys : List β) : List (α × β) :=
  xs.flatMap fun x => ys.map fun y => (x,y)

private theorem pair_mem {xs : List α} {ys : List β} {x : α} {y : β}
    (hx : x ∈ xs) (hy : y ∈ ys) : (x,y) ∈ pairs xs ys :=
  List.mem_flatMap.mpr ⟨x, hx, List.mem_map.mpr ⟨y, hy, rfl⟩⟩

private theorem pair_length (xs : List α) (ys : List β) :
    (pairs xs ys).length = xs.length * ys.length := by
  simp [pairs, List.length_flatMap, List.map_const', List.sum_replicate_nat]

private def words (alphabet : List α) : Nat → List (List α)
  | 0 => [[]]
  | k+1 => (pairs alphabet (words alphabet k)).map fun p => p.1 :: p.2

private theorem words_mem (alphabet : List α) (full : ∀ a, a ∈ alphabet)
    (l : List α) : l ∈ words alphabet l.length := by
  induction l with
  | nil => simp [words]
  | cons a t ih =>
    rw [List.length_cons, words]
    exact List.mem_map.mpr ⟨(a,t), pair_mem (full a) ih, rfl⟩

private theorem words_length (alphabet : List α) (k : Nat) :
    (words alphabet k).length = alphabet.length ^ k := by
  induction k with
  | zero => simp [words]
  | succ k ih =>
    rw [words, List.length_map, pair_length, ih, Nat.pow_succ, Nat.mul_comm]

private def addBit (b : Bool) (tail : Bits n) : Bits (n+1) :=
  Fin.cases b tail

private theorem addBit_eta (x : Bits (n+1)) :
    addBit (x 0) (x ∘ Fin.succ) = x := by
  funext i
  cases i using Fin.cases <;> rfl

private def vectors : (n : Nat) → List (Bits n)
  | 0 => [fun _ => false]
  | k+1 => (vectors k).map (addBit false) ++ (vectors k).map (addBit true)

private theorem vectors_mem (x : Bits n) : x ∈ vectors n := by
  induction n with
  | zero =>
    simp only [vectors, List.mem_singleton]
    funext i
    exact Fin.elim0 i
  | succ n ih =>
    have mem := ih (x ∘ Fin.succ)
    have eq := addBit_eta x
    rw [vectors, List.mem_append]
    cases h : x 0 with
    | false => exact .inl (List.mem_map.mpr ⟨_, mem, by rw [← h, eq]⟩)
    | true => exact .inr (List.mem_map.mpr ⟨_, mem, by rw [← h, eq]⟩)

private theorem vectors_length (k : Nat) : (vectors k).length = 2^k := by
  induction k with
  | zero => rfl
  | succ k ih => simp [vectors, ih, Nat.pow_succ, Nat.mul_two]

/-- Pascal recurrence, with values zero above the diagonal. -/
def binom : Nat → Nat → Nat
  | 0, 0 => 1
  | 0, _+1 => 0
  | _+1, 0 => 1
  | n+1, k+1 => binom n (k+1) + binom n k

private def masks : (n : Nat) → Nat → List (Bits n)
  | 0, 0 => [fun _ => false]
  | 0, _+1 => []
  | n+1, 0 => (masks n 0).map (addBit false)
  | n+1, k+1 => (masks n (k+1)).map (addBit false) ++ (masks n k).map (addBit true)

private theorem binom_zero (n : Nat) : binom n 0 = 1 := by cases n <;> rfl

private theorem masks_length (n k : Nat) : (masks n k).length = binom n k := by
  induction n generalizing k with
  | zero => cases k <;> rfl
  | succ n ih => cases k <;> simp [masks, ih, binom, binom_zero]

private theorem masks_mem (x : Bits n) : x ∈ masks n (weight x) := by
  induction n with
  | zero =>
    have h : weight x = 0 := rfl
    rw [h, masks, List.mem_singleton]
    funext i
    exact Fin.elim0 i
  | succ n ih =>
    have hw : weight x = weight (x ∘ Fin.succ) + if x 0 then 1 else 0 := by
      rw [weight, List.finRange_succ, List.countP_cons, List.countP_map]
      rfl
    have mem := ih (x ∘ Fin.succ)
    have eq := addBit_eta x
    rw [hw]
    cases h : x 0 with
    | true =>
      simp only [if_true, masks, List.mem_append]
      exact .inr (List.mem_map.mpr ⟨_, mem, by rw [← h, eq]⟩)
    | false =>
      simp only [Bool.false_eq_true, if_false, Nat.add_zero]
      cases hw' : weight (x ∘ Fin.succ) <;> rw [hw'] at mem
      · rw [masks]
        exact List.mem_map.mpr ⟨_, mem, by rw [← h, eq]⟩
      · rw [masks, List.mem_append]
        exact .inl (List.mem_map.mpr ⟨_, mem, by rw [← h, eq]⟩)

private def tokens (w : Nat) : List (Token w) :=
  pairs (pairs (List.finRange w) [false,true]) [false,true]

private theorem tokens_mem (a : Token w) : a ∈ tokens w := by
  obtain ⟨⟨j, b⟩, e⟩ := a
  exact pair_mem (pair_mem (inRange j) (by cases b <;> simp)) (by cases e <;> simp)

private theorem tokens_length (w : Nat) : (tokens w).length = 4*w := by
  simp only [tokens, pair_length, List.length_finRange, List.length_cons, List.length_nil]
  omega

def image (f : List (Clause n w)) (inputs : List (Bits n × Bits n)) :=
  inputs.map fun p => compress f p.1 p.2

theorem image_nodup (f : List (Clause n w)) (inputs : List (Bits n × Bits n))
    (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1) : (image f inputs).Nodup := by
  induction inputs with
  | nil => simp [image]
  | cons p ps ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp nd
    simp only [image, List.map_cons, List.nodup_cons]
    refine ⟨?_, ih rest (fun q hq => sat q (List.mem_cons_of_mem _ hq))⟩
    intro h
    obtain ⟨q, hq, eq⟩ := List.mem_map.mp h
    obtain ⟨hy, hm⟩ := compress_injective f q.1 q.2 p.1 p.2
      (sat q (List.mem_cons_of_mem _ hq)) (sat p (List.mem_cons_self ..)) eq
    have hx : q = p := Prod.ext hy hm
    exact fresh (hx ▸ hq)

/-- For fixed short clauses and fixed t and s, the full count of distinct
input pairs is bounded using the residual mask of weight t-s. -/
theorem compress_count (f : List (Clause n w)) (t s : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1)
    (initial : ∀ p ∈ inputs, weight p.2 = t)
    (revealed : ∀ p ∈ inputs, (compress f p.1 p.2).2.2.length = s) :
    inputs.length ≤ 2^n * binom n (t-s) * (4*w)^s := by
  have bound := cover_bound (image f inputs)
    (pairs (vectors n) (pairs (masks n (t-s)) (words (tokens w) s)))
    (image_nodup f inputs nd sat)
  have incl : ∀ z ∈ image f inputs,
      z ∈ pairs (vectors n) (pairs (masks n (t-s)) (words (tokens w) s)) := by
    intro z hz
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hz
    have total := compress_length f p.1 p.2
    rw [initial p hp, revealed p hp] at total
    have rem : weight (compress f p.1 p.2).2.1 = t - s := by omega
    have hm := masks_mem (compress f p.1 p.2).2.1
    have hw := words_mem (tokens w) tokens_mem (compress f p.1 p.2).2.2
    rw [rem] at hm
    rw [revealed p hp] at hw
    exact pair_mem (vectors_mem _) (pair_mem hm hw)
  simpa only [image, List.length_map, pair_length, vectors_length, masks_length,
    words_length, tokens_length, Nat.mul_assoc] using bound incl

#print axioms image_nodup
#print axioms compress_count

private theorem adjacent (n k : Nat) :
    binom n (k+1) * (k+1) + binom n k * k = binom n k * n := by
  induction n generalizing k with
  | zero =>
    cases k <;> simp [binom]
  | succ n ih =>
    cases k with
    | zero =>
      have h := ih 0
      simp [binom_zero] at h
      simp [binom, binom_zero, h]
    | succ k =>
      have h := ih k
      have g := ih (k+1)
      simp only [binom]
      simp only [Nat.add_mul, Nat.mul_succ] at *
      omega

theorem geometric (n w t s : Nat) (scale : 12*w*t + t ≤ n) (st : s ≤ t) :
    binom n (t-s) * (12*w)^s ≤ binom n t := by
  induction s with
  | zero => simp
  | succ s ih =>
    let k := t - (s+1)
    have hkt : k + 1 ≤ t := by unfold k; omega
    have sc := Nat.mul_le_mul_left (12*w) hkt
    have step : binom n k * (12*w) ≤ binom n (k+1) := by
      have h := Nat.mul_le_mul_left (binom n k)
        (show 12*w*(k+1) + k ≤ n by omega)
      rw [Nat.mul_add, ← Nat.mul_assoc] at h
      have g := adjacent n k
      exact Nat.le_of_mul_le_mul_right (c := k+1) (by omega) (Nat.succ_pos k)
    have next := ih (by omega)
    rw [show t-s = k+1 by unfold k; omega] at next
    rw [Nat.pow_succ, Nat.mul_comm ((12*w)^s), ← Nat.mul_assoc]
    exact Nat.le_trans (Nat.mul_le_mul_right _ step) next

/-- A version without division: the fraction of all pairs with exactly s
revealed bits and a satisfying assignment is at most 3^(-s).
The denominator is indexed by *all* assignments and masks of weight t. -/
theorem compress_geometric (f : List (Clause n w)) (t s : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1)
    (initial : ∀ p ∈ inputs, weight p.2 = t)
    (revealed : ∀ p ∈ inputs, (compress f p.1 p.2).2.2.length = s)
    (scale : 12*w*t + t ≤ n) :
    inputs.length * 3^s ≤ 2^n * binom n t := by
  cases inputs with
  | nil => simp
  | cons a l =>
    have h := compress_length f a.1 a.2
    rw [initial a (by simp), revealed a (by simp)] at h
    have st : s ≤ t := by omega
    have bound := compress_count f t s (a :: l) nd sat initial revealed
    refine Nat.le_trans (Nat.mul_le_mul_right (3^s) bound) ?_
    rw [Nat.mul_assoc (2^n * binom n (t-s)), ← Nat.mul_pow,
        show 4*w*3 = 12*w by omega, Nat.mul_assoc]
    exact Nat.mul_le_mul_left _ (geometric n w t s scale st)

/-- Constants in the short-clause argument. -/
theorem short_count (f : List (Clause n w)) (r s : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1)
    (initial : ∀ p ∈ inputs, weight p.2 = 32*(r+1))
    (revealed : ∀ p ∈ inputs, (compress f p.1 p.2).2.2.length = s)
    (width : 1 ≤ w) (large : 512*w*(r+1) ≤ n) :
    inputs.length * 3^s ≤ 2^n * binom n (32*(r+1)) := by
  apply compress_geometric f _ _ inputs nd sat initial revealed
  rw [← Nat.mul_assoc (12*w), ← Nat.add_mul]
  exact Nat.le_trans (Nat.mul_le_mul_right _ (by omega)) large

#print axioms short_count
end ProjectionDecode
