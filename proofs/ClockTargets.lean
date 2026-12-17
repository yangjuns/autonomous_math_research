/- Internal transcription of the canonical-target argument in
   docs/UNARY_CLOCK_REVIEW.md. Unary sets are predicates of lengths.
   The class predicates are parameters. No machine model is defined here. -/
set_option autoImplicit false
namespace ClockTargets

def Often (A : Nat → Prop) : Prop :=
  ∀ b, ∃ n, b ≤ n ∧ A n

def FiniteIntersection (A B : Nat → Prop) : Prop :=
  ∃ b, ∀ n, b ≤ n → A n → B n → False

/-- With d fixed across the targets, no single positive k covers all of F d.
    Both j and k range over positive degrees in the archived argument. -/
theorem noUniformDegree (D F : Nat → (Nat → Prop) → Prop)
    (S : Nat → Nat → Prop) (d : Nat)
    (hits : ∀ j, 1 ≤ j → ∀ B, D j B → Often B → Often (fun n => B n ∧ S j n))
    (avoid : ∀ j, 1 ≤ j → ∃ B, F d B ∧ Often B ∧ FiniteIntersection B (S j)) :
    ¬ ∃ k, 1 ≤ k ∧ ∀ B, F d B → D k B := by
  rintro ⟨k, hk, incl⟩
  obtain ⟨B, hf, inf, b, disjoint⟩ := avoid k hk
  obtain ⟨n, hn, hb, hs⟩ := hits k hk B (incl B hf) inf b
  exact disjoint n hn hb hs

/-- The implication from a proposed containment Q to a uniform deterministic
    degree for each fixed verifier degree is explicitly assumed in packing. -/
theorem conditionalExclusion (D F : Nat → (Nat → Prop) → Prop)
    (S : Nat → Nat → Prop) (Q : Prop)
    (hits : ∀ j, 1 ≤ j → ∀ B, D j B → Often B → Often (fun n => B n ∧ S j n))
    (avoid : ∃ d, 1 ≤ d ∧ ∀ j, 1 ≤ j →
      ∃ B, F d B ∧ Often B ∧ FiniteIntersection B (S j))
    (packing : Q → ∀ d, 1 ≤ d → ∃ k, 1 ≤ k ∧ ∀ B, F d B → D k B) :
    ¬ Q := by
  intro h
  obtain ⟨d, hd, witnesses⟩ := avoid
  exact noUniformDegree D F S d hits witnesses (packing h d hd)

/- Arithmetic used in the packing argument. These bounds do not implement
   decoding, simulation, or the construction of the unary table. -/
def pairLength (i n : Nat) : Nat := 2 ^ i * (2 * n + 1)

theorem pairBounds (i n : Nat) : i ≤ pairLength i n ∧ n ≤ pairLength i n := by
  unfold pairLength
  exact ⟨Nat.le_trans (Nat.le_of_lt Nat.lt_two_pow_self)
           (Nat.le_mul_of_pos_right _ (Nat.succ_pos _)),
         Nat.le_trans (by omega : n ≤ 2 * n + 1)
           (Nat.le_mul_of_pos_left _ Nat.one_le_two_pow)⟩

theorem clockBound (i n c d : Nat) (hc : c ≤ i) :
    c * (n + 1) ^ d ≤ (pairLength i n + 1) ^ (d + 1) := by
  obtain ⟨hi, hn⟩ := pairBounds i n
  rw [Nat.pow_succ, Nat.mul_comm c]
  exact Nat.mul_le_mul (Nat.pow_le_pow_left (Nat.succ_le_succ hn) d)
    (Nat.le_trans (Nat.le_trans hc hi) (Nat.le_succ _))

theorem pairLinear (i n : Nat) :
    pairLength i n + 1 ≤ 2 ^ (i + 1) * (n + 1) := by
  unfold pairLength
  calc
    _ ≤ 2 ^ i * (2 * n + 1) + 2 ^ i := Nat.add_le_add_left Nat.one_le_two_pow _
    _ = 2 ^ i * (2 * n + 1 + 1) := (Nat.mul_succ _ _).symm
    _ = 2 ^ (i + 1) * (n + 1) := by
      rw [Nat.pow_succ, Nat.mul_assoc, show 2 * n + 1 + 1 = 2 * (n + 1) by omega]

/-- For a table with one degree k, adding a row-dependent linear preparation
    cost preserves k. Constants and thresholds in the conclusion may vary
    with the row. Both cost estimates are hypotheses about numerical functions. -/
theorem rowDegree (k : Nat) (hk : 1 ≤ k)
    (table : Nat → Nat) (prepare : Nat → Nat → Nat)
    (ht : ∃ c t, ∀ N, t ≤ N → table N ≤ c * (N + 1) ^ k)
    (hp : ∀ i, ∃ a u, ∀ n, u ≤ n → prepare i n ≤ a * (n + 1)) :
    ∀ i, ∃ b v, ∀ n, v ≤ n →
      prepare i n + table (pairLength i n) ≤ b * (n + 1) ^ k := by
  obtain ⟨c, t, clock⟩ := ht
  intro i
  obtain ⟨a, u, linear⟩ := hp i
  refine ⟨a + c * (2 ^ (i + 1)) ^ k, max t u, ?_⟩
  intro n hn
  have ht' := Nat.le_trans (Nat.le_trans (Nat.le_max_left t u) hn) (pairBounds i n).2
  have hu := Nat.le_trans (Nat.le_max_right t u) hn
  have hpow : n + 1 ≤ (n + 1) ^ k := by
    simpa only [Nat.pow_one] using Nat.pow_le_pow_right (Nat.succ_pos n) hk
  rw [Nat.add_mul]
  apply Nat.add_le_add
  · exact Nat.le_trans (linear n hu) (Nat.mul_le_mul_left a hpow)
  · apply Nat.le_trans (clock _ ht')
    rw [Nat.mul_assoc, ← Nat.mul_pow]
    exact Nat.mul_le_mul_left c (Nat.pow_le_pow_left (pairLinear i n) k)

end ClockTargets
