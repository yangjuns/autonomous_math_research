import Std

/- An encoding by revealed variables.
   Clause order and the formula are fixed. Clause positions are distinct;
   the record contains positions and bits, never the variable names.
   A list of steps represents the step boundaries. -/
namespace ProjectionDecode

abbrev Bits (n : Nat) := Fin n → Bool

structure Clause (n w : Nat) where
  used : Bits n
  sign : Bits n
  pos : Fin n → Fin w
  distinct : ∀ i j, used i = true → used j = true → pos i = pos j → i = j

variable {n w : Nat}

abbrev Step (w : Nat) := List (Fin w × Bool)

@[ext] structure Code (n w : Nat) where
  bits : Bits n
  live : Bits n
  steps : List (Step w)

def satisfied (c : Clause n w) (y : Bits n) : Prop :=
  ∃ i, c.used i = true ∧ y i = c.sign i

def fixedTrue (c : Clause n w) (y m : Bits n) : Prop :=
  ∃ i, c.used i = true ∧ m i = false ∧ y i = c.sign i

theorem inRange (i : Fin n) : i ∈ List.finRange n := by
  simp [List.finRange, List.mem_ofFn]

instance (c : Clause n w) (y m : Bits n) : Decidable (fixedTrue c y m) := by
  let p := (List.finRange n).any (fun i => c.used i && !m i && (y i == c.sign i))
  exact decidable_of_iff (p = true) (by simp [p, List.any_eq_true, inRange, fixedTrue, and_assoc])

def erase (c : Clause n w) (m : Bits n) : Bits n :=
  fun i => if c.used i then false else m i

def save (c : Clause n w) (y m : Bits n) : Step w :=
  ((List.finRange n).filter (fun i => c.used i && m i)).map (fun i => (c.pos i, y i))

def mark (c : Clause n w) (y m : Bits n) (tail : Code n w) : Code n w :=
  ⟨fun i => if c.used i && m i then !(c.sign i) else tail.bits i,
   tail.live, save c y m :: tail.steps⟩

-- Recursively marking the suffix first gives the same disjoint writes.
def encode (f : List (Clause n w)) (y m : Bits n) : Code n w :=
  match f with
  | [] => ⟨y, m, []⟩
  | c :: cs =>
    if fixedTrue c y m then encode cs y m
    else mark c y m (encode cs y (erase c m))

theorem unchanged (f : List (Clause n w)) (y m : Bits n)
    (i : Fin n) (h : m i = false) : (encode f y m).bits i = y i := by
  induction f generalizing m with
  | nil => rfl
  | cons c cs ih =>
    rw [encode]
    split
    · exact ih m h
    · have e : erase c m i = false := by simp [erase, h]
      simp [mark, h, ih _ e]

-- A decoder can tell whether a step occurred without knowing the input mask.
theorem visible (c : Clause n w) (cs : List (Clause n w)) (y m : Bits n) :
    satisfied c (encode (c :: cs) y m).bits ↔ fixedTrue c y m := by
  rw [encode]
  split
  next h =>
    refine ⟨fun _ => h, ?_⟩
    rintro ⟨i, hi, hm, hv⟩
    exact ⟨i, hi, (unchanged cs y m i hm).trans hv⟩
  next h =>
    refine ⟨?_, fun p => (h p).elim⟩
    rintro ⟨i, hi, hv⟩
    cases hm : m i with
    | false =>
      have e : erase c m i = false := by simp [erase, hi]
      exact ⟨i, hi, hm, by simpa [mark, hi, hm, unchanged cs y _ i e] using hv⟩
    | true => simp [mark, hi, hm] at hv

theorem recorded (c : Clause n w) (y m : Bits n) (i : Fin n)
    (hi : c.used i = true) (b : Bool) :
    (c.pos i, b) ∈ save c y m ↔ m i = true ∧ y i = b := by
  simp only [save, List.mem_map, List.mem_filter, inRange,
             true_and, Bool.and_eq_true, Prod.mk.injEq]
  constructor
  · rintro ⟨j, ⟨hj, hm⟩, hp, hb⟩
    have eq := c.distinct j i hj hi hp
    subst j
    exact ⟨hm, hb⟩
  · rintro ⟨hm, hb⟩
    exact ⟨i, ⟨hi, hm⟩, rfl, hb⟩

theorem save_agree {c : Clause n w} {y m v u : Bits n}
    (h : save c y m = save c v u) (i : Fin n) (hi : c.used i = true) :
    m i = u i ∧ (m i = true → y i = v i) := by
  have stored (b : Bool) : (m i = true ∧ y i = b) ↔ (u i = true ∧ v i = b) := by
    rw [← recorded c y m i hi b, ← recorded c v u i hi b, h]
  cases hm : m i with
  | true =>
    obtain ⟨hu, he⟩ := (stored (y i)).mp ⟨hm, rfl⟩
    exact ⟨hu.symm, fun _ => he.symm⟩
  | false =>
    cases hu : u i with
    | false => simp
    | true =>
      have eq := ((stored (v i)).mpr ⟨hu, rfl⟩).1
      simp [hm] at eq

-- Undo one batch of marks before applying the induction hypothesis.
theorem unmark {c : Clause n w} {cs : List (Clause n w)} {y m v u : Bits n}
    (h : mark c y m (encode cs y (erase c m)) =
         mark c v u (encode cs v (erase c u))) :
    encode cs y (erase c m) = encode cs v (erase c u) ∧ save c y m = save c v u := by
  simp only [mark, Code.mk.injEq, List.cons.injEq] at h
  obtain ⟨hbits, hlive, hsave, hsteps⟩ := h
  refine ⟨?_, hsave⟩
  have h' : (encode cs y (erase c m)).bits = (encode cs v (erase c u)).bits := by
    funext i
    have eq := congrFun hbits i
    cases hi : c.used i with
    | true =>
      obtain ⟨hu, hy⟩ := save_agree hsave i hi
      cases hm : m i with
      | true =>
        rw [unchanged _ _ _ i (by simp [erase, hi]), unchanged _ _ _ i (by simp [erase, hi])]
        exact hy hm
      | false => simpa [hi, ← hu, hm] using eq
    | false => simpa [hi] using eq
  exact Code.ext h' hlive hsteps

-- Step boundaries are explicit here. This version even tolerates unsatisfied
-- assignments (whose encoding can contain empty steps).
theorem encode_injective (f : List (Clause n w)) (y m v u : Bits n)
    (h : encode f y m = encode f v u) : y = v ∧ m = u := by
  induction f generalizing m u with
  | nil => exact ⟨congrArg Code.bits h, congrArg Code.live h⟩
  | cons c cs ih =>
    have flag : fixedTrue c y m ↔ fixedTrue c v u := by
      rw [← visible c cs y m, ← visible c cs v u, h]
    by_cases t : fixedTrue c y m
    · rw [encode, encode, if_pos t, if_pos (flag.mp t)] at h
      exact ih _ _ h
    · rw [encode, encode, if_neg t, if_neg (mt flag.mpr t)] at h
      obtain ⟨tail, step⟩ := unmark h
      obtain ⟨hy, hm⟩ := ih _ _ tail
      refine ⟨hy, ?_⟩
      funext i
      cases hi : c.used i with
      | true => exact (save_agree step i hi).1
      | false => simpa [erase, hi] using congrFun hm i

-- On satisfying inputs, every marked clause contributes a nonempty step,
-- so a single end-of-step bit per position suffices.
theorem nonempty_steps (f : List (Clause n w)) (y m : Bits n)
    (sat : ∀ c ∈ f, satisfied c y) : ∀ s ∈ (encode f y m).steps, s ≠ [] := by
  induction f generalizing m with
  | nil => simp [encode]
  | cons c cs ih =>
    have hs : ∀ d ∈ cs, satisfied d y := fun d hd => sat d (List.mem_cons_of_mem _ hd)
    rw [encode]
    split
    · exact ih m hs
    next h =>
      intro s hmem
      rcases List.mem_cons.mp hmem with rfl | ht
      · obtain ⟨i, hi, hv⟩ := sat c (List.mem_cons_self ..)
        have hm : m i = true := by
          cases he : m i
          · exact False.elim (h ⟨i, hi, he, hv⟩)
          · rfl
        have mem := (recorded c y m i hi (y i)).mpr ⟨hm, rfl⟩
        intro bad
        simp [bad] at mem
      · exact ih _ hs _ ht

abbrev Token (w : Nat) := (Fin w × Bool) × Bool

def packOne : Step w → List (Token w)
  | [] => []
  | a :: rest => (a, rest.isEmpty) :: packOne rest

def unpack : List (Token w) → List (Step w)
  | [] => []
  | (a, true) :: tail => [a] :: unpack tail
  | (a, false) :: tail =>
    match unpack tail with
    | [] => []
    | s :: ss => (a :: s) :: ss

theorem read_step (s : Step w) (rest : List (Token w)) (h : s ≠ []) :
    unpack (packOne s ++ rest) = s :: unpack rest := by
  induction s with
  | nil => contradiction
  | cons a s ih =>
    cases s with
    | nil => rfl
    | cons b t =>
      change (match unpack (packOne (b :: t) ++ rest) with
        | [] => []
        | v :: vs => (a :: v) :: vs) = _
      rw [ih (by simp)]

theorem read_all (ss : List (Step w)) (h : ∀ s ∈ ss, s ≠ []) :
    unpack (ss.flatMap packOne) = ss := by
  induction ss with
  | nil => rfl
  | cons s ss ih =>
    rw [List.flatMap_cons, read_step _ _ (h s (List.mem_cons_self ..)),
        ih (fun a ha => h a (List.mem_cons_of_mem _ ha))]

def compress (f : List (Clause n w)) (y m : Bits n) :
    Bits n × Bits n × List (Token w) :=
  let c := encode f y m
  (c.bits, c.live, c.steps.flatMap packOne)

theorem compress_injective (f : List (Clause n w)) (y m v u : Bits n)
    (sy : ∀ c ∈ f, satisfied c y) (sv : ∀ c ∈ f, satisfied c v)
    (h : compress f y m = compress f v u) : y = v ∧ m = u := by
  simp only [compress, Prod.mk.injEq] at h
  apply encode_injective f
  refine Code.ext h.1 h.2.1 ?_
  exact (read_all _ (nonempty_steps f y m sy)).symm.trans
    ((congrArg unpack h.2.2).trans (read_all _ (nonempty_steps f v u sv)))

def weight (m : Bits n) := (List.finRange n).countP m

theorem save_length (c : Clause n w) (y m : Bits n) :
    (save c y m).length + weight (erase c m) = weight m := by
  unfold save weight
  rw [List.length_map, ← List.countP_eq_length_filter]
  induction List.finRange n with
  | nil => rfl
  | cons i is ih =>
    simp only [List.countP_cons]
    cases hi : c.used i <;> cases hm : m i <;>
      simp [erase, hi, hm] at * <;> omega

theorem pack_length (s : Step w) : (packOne s).length = s.length := by
  induction s with
  | nil => rfl
  | cons a s ih => simp [packOne, ih]

-- The number of tokens of the 4w-symbol alphabet is the number of
-- coordinates revealed. The decoder is not given their initial set.
theorem compress_length (f : List (Clause n w)) (y m : Bits n) :
    (compress f y m).2.2.length + weight (compress f y m).2.1 = weight m := by
  unfold compress
  induction f generalizing m with
  | nil => simp [encode]
  | cons c cs ih =>
    simp only [encode]
    split
    · exact ih m
    · simp only [mark, List.flatMap_cons, List.length_append, pack_length]
      rw [Nat.add_assoc, ih, save_length]

end ProjectionDecode

/- Counting the legal codewords of a fixed ordered CNF.
   The enumeration need only cover the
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

end ProjectionDecode

/- A finite geometric tail, counted over all assignments and weight-t masks.
   Splitting the input list by its exact reveal count keeps the proof in ℕ. -/
namespace ProjectionDecode

variable {n w : Nat}

/-- Any duplicate-free list of satisfying pairs with at least d reveals.
    The right side uses *all* assignments, regardless of satisfaction. -/
theorem compress_tail (f : List (Clause n w)) (t d : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1)
    (initial : ∀ p ∈ inputs, weight p.2 = t)
    (revealed : ∀ p ∈ inputs, d ≤ (compress f p.1 p.2).2.2.length)
    (scale : 12*w*t + t ≤ n) :
    inputs.length * 3^d * 2 ≤ 2^n * binom n t * 3 := by
  -- k counts how many distinct reveal counts can still occur.
  suffices ∀ k : Nat, t < d + k →
      inputs.length * 3^d * 2 ≤ 2^n * binom n t * 3 from
    this (t+1) (by omega)
  intro k
  induction k generalizing d inputs with
  | zero =>
    intro bound
    cases inputs with
    | nil => simp
    | cons p ps =>
      have total := compress_length f p.1 p.2
      rw [initial p (by simp)] at total
      have low := revealed p (by simp)
      omega
  | succ k ih =>
    intro bound
    let hit := fun p : Bits n × Bits n => decide ((compress f p.1 p.2).2.2.length = d)
    have exactPart := compress_geometric f t d (inputs.filter hit)
      (List.filter_sublist.nodup nd)
      (fun p h => sat p (List.mem_filter.mp h).1)
      (fun p h => initial p (List.mem_filter.mp h).1)
      (fun _ h => of_decide_eq_true (List.mem_filter.mp h).2) scale
    have tailPart := ih (d+1) (inputs.filter (fun p => !hit p))
      (List.filter_sublist.nodup nd)
      (fun p h => sat p (List.mem_filter.mp h).1)
      (fun p h => initial p (List.mem_filter.mp h).1)
      (by
        intro p h
        obtain ⟨hp, hmiss⟩ := List.mem_filter.mp h
        have low := revealed p hp
        simp [hit] at hmiss
        omega) (by omega)
    have split := (List.filter_append_perm hit inputs).length_eq
    rw [List.length_append] at split
    rw [← split, Nat.add_mul]
    rw [Nat.pow_succ, ← Nat.mul_assoc] at tailPart
    omega

/-- Parameters for the ordered short clauses. -/
theorem short_tail (f : List (Clause n w)) (r d : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (sat : ∀ p ∈ inputs, ∀ c ∈ f, satisfied c p.1)
    (initial : ∀ p ∈ inputs, weight p.2 = 32*(r+1))
    (revealed : ∀ p ∈ inputs, d ≤ (compress f p.1 p.2).2.2.length)
    (width : 1 ≤ w) (large : 512*w*(r+1) ≤ n) :
    inputs.length * 3^d * 2 ≤ 2^n * binom n (32*(r+1)) * 3 := by
  apply compress_tail f _ _ inputs nd sat initial revealed
  rw [← Nat.mul_assoc (12*w), ← Nat.add_mul]
  exact Nat.le_trans (Nat.mul_le_mul_right _ (by omega)) large

end ProjectionDecode

namespace ProjectionDecode

variable {n w : Nat}

-- A computable test for membership in the tail for a single formula.
private def hitsTail (f : List (Clause n w)) (d : Nat) (p : Bits n × Bits n) : Bool :=
  (f.all fun c => (List.finRange n).any fun i => c.used i && (p.1 i == c.sign i)) &&
    decide (d ≤ (compress f p.1 p.2).2.2.length)

private theorem hitsTail_iff (f : List (Clause n w)) (d : Nat) (p : Bits n × Bits n) :
    hitsTail f d p = true ↔
    (∀ c ∈ f, satisfied c p.1) ∧ d ≤ (compress f p.1 p.2).2.2.length := by
  simp [hitsTail, List.all_eq_true, List.any_eq_true, satisfied, inRange]

/-- A union of formula-specific tails. Each input pair may have its own
    witness formula. Assign it to the first witness, counting it once. -/
theorem compress_tail_cover (fs : List (List (Clause n w))) (t d : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (initial : ∀ p ∈ inputs, weight p.2 = t)
    (covered : ∀ p ∈ inputs, ∃ f ∈ fs,
      (∀ c ∈ f, satisfied c p.1) ∧ d ≤ (compress f p.1 p.2).2.2.length)
    (scale : 12*w*t + t ≤ n) :
    inputs.length * 3^d * 2 ≤ (2^n * binom n t * 3) * fs.length := by
  induction fs generalizing inputs with
  | nil =>
    cases inputs with
    | nil => simp
    | cons a l => obtain ⟨_, h, _⟩ := covered a (by simp); contradiction
  | cons f rest ih =>
    have first := compress_tail f t d (inputs.filter (hitsTail f d))
      (List.filter_sublist.nodup nd)
      (fun p h => ((hitsTail_iff f d p).mp (List.mem_filter.mp h).2).1)
      (fun p h => initial p (List.mem_filter.mp h).1)
      (fun p h => ((hitsTail_iff f d p).mp (List.mem_filter.mp h).2).2) scale
    have others := ih (inputs.filter (fun p => !hitsTail f d p))
      (List.filter_sublist.nodup nd)
      (fun p h => initial p (List.mem_filter.mp h).1)
      (by
        intro p h
        obtain ⟨hp, hmiss⟩ := List.mem_filter.mp h
        obtain ⟨g, hmem, htail⟩ := covered p hp
        rcases List.mem_cons.mp hmem with rfl | hrest
        · rw [(hitsTail_iff _ _ _).mpr htail] at hmiss
          contradiction
        · exact ⟨g, hrest, htail⟩)
    have split := (List.filter_append_perm (hitsTail f d) inputs).length_eq
    rw [List.length_append] at split
    rw [← split, Nat.add_mul, Nat.add_mul, List.length_cons, Nat.mul_succ]
    exact Nat.le_trans (Nat.add_le_add first others) (Nat.le_of_eq (Nat.add_comm _ _))

/-- At most 2^r different ordered lists, with the short-clause parameters.
    At most 1/18 of all pairs have a satisfying witness with r+3 or
    more reveals. No independence assumption on the witnesses is needed. -/
theorem short_tail_union (fs : List (List (Clause n w))) (r : Nat)
    (inputs : List (Bits n × Bits n)) (nd : inputs.Nodup)
    (initial : ∀ p ∈ inputs, weight p.2 = 32*(r+1))
    (covered : ∀ p ∈ inputs, ∃ f ∈ fs,
      (∀ c ∈ f, satisfied c p.1) ∧ r+3 ≤ (compress f p.1 p.2).2.2.length)
    (count : fs.length ≤ 2^r) (width : 1 ≤ w) (large : 512*w*(r+1) ≤ n) :
    inputs.length * 18 ≤ 2^n * binom n (32*(r+1)) := by
  have scale : 12*w*(32*(r+1)) + 32*(r+1) ≤ n := by
    rw [← Nat.mul_assoc (12*w), ← Nat.add_mul]
    exact Nat.le_trans (Nat.mul_le_mul_right _ (by omega)) large
  have h := Nat.le_trans (compress_tail_cover fs _ _ inputs nd initial covered scale)
    (Nat.mul_le_mul_left _ (Nat.le_trans count (Nat.pow_le_pow_left (by decide : 2 ≤ 3) r)))
  rw [Nat.pow_add, ← Nat.mul_assoc inputs.length,
      show (3 : Nat)^3 = 27 by decide, Nat.mul_right_comm _ 3 (3^r)] at h
  apply Nat.le_of_mul_le_mul_right (c := 3^r) _ (Nat.pow_pos (by decide))
  rw [Nat.mul_right_comm inputs.length 18 (3^r)]
  omega

end ProjectionDecode
