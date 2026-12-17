import Std

/- The reveal encoding from step 4 of docs/PROJECTION_ENCODING.md.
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

#print axioms compress_injective
#print axioms compress_length
end ProjectionDecode
