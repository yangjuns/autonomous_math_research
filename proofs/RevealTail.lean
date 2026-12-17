import ProjectionCounts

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

#print axioms compress_tail
#print axioms short_tail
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
    At most 1/18 of all pairs admit any satisfying witness with r+3 or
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

#print axioms compress_tail_cover
#print axioms short_tail_union
end ProjectionDecode
