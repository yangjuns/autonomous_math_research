
namespace Masked
open Preview

/-- Sparse conflict pairs give a two-row obstruction. The hidden endpoint
    need not lie beyond the largest readable column of its own decision. -/
theorem necessary {W E : Table} (fin : LocallyFinite W) (future : Forward E)
    (good : Feasible W E) : Covered W E := by
  obtain ⟨F, reads, works⟩ := good
  apply Classical.byContradiction
  intro bad
  have can (b : Nat) : ∃ p : Nat × Nat, b ≤ p.1 ∧ E p.1 p.2 ∧ ¬ W p.1 p.2 := by
    apply Classical.byContradiction
    intro none
    apply bad
    refine ⟨b, ?_⟩
    intro x bx y edge
    apply Classical.byContradiction
    exact fun hidden => none ⟨(x, y), bx, edge, hidden⟩

  -- Start each later pair beyond both the endpoint and the whole read mask.
  let pick (b : Nat) := Classical.choose (can b)
  let top (n : Nat) := Classical.choose (fin n)
  let cut : Nat → Nat := Nat.rec (motive := fun _ => Nat) 0
    (fun _ b => max (pick b).2 (top (pick b).1) + 1)
  let x (i : Nat) := (pick (cut i)).1
  let y (i : Nat) := (pick (cut i)).2
  have pair (i : Nat) : cut i ≤ x i ∧ E (x i) (y i) ∧ ¬ W (x i) (y i) :=
    Classical.choose_spec (can (cut i))
  have forward (i : Nat) : x i < y i := future _ _ (pair i).2.1
  have step (i : Nat) : max (y i) (top (x i)) < x (i + 1) := (pair (i + 1)).1
  have ordered (i j : Nat) (ij : i < j) : y i < x j ∧ top (x i) < x j := by
    induction j with
    | zero => omega
    | succ j ih =>
      by_cases eq : i = j
      · subst j
        have := step i
        omega
      · have := ih (by omega)
        have := forward j
        have := step j
        omega
  have high (i : Nat) : i ≤ x i := by
    induction i with
    | zero => exact Nat.zero_le _
    | succ i ih =>
      have := forward i
      have := step i
      omega
  have hidden (i j : Nat) (le : i ≤ j) : ¬ W (x i) (y j) := by
    by_cases eq : i = j
    · subst j
      exact (pair i).2.2
    intro seen
    have bound : y j < top (x i) := Classical.choose_spec (fin (x i)) _ seen
    have := (ordered i j (by omega)).2
    have := forward j
    omega

  -- The trace is indexed by pairs. Its bit at i supplies row 1 at y i.
  let input : Table → Table := fun X r t =>
    (r = 0 ∧ ∃ i, x i = t) ∨ (r = 1 ∧ ∃ i, y i = t ∧ X i 0)
  let decideAt : Table → Table := fun X i _ => F (input X) (x i)
  have causal : Causal decideAt := by
    intro i X Y old
    funext r
    apply propext
    change F (input X) (x i) ↔ F (input Y) (x i)
    apply reads
    intro a t seen
    unfold input
    apply or_congr Iff.rfl
    apply and_congr Iff.rfl
    apply exists_congr
    intro j
    apply and_congr_right
    intro eq
    have earlier : j < i := Nat.lt_of_not_ge (fun le => hidden i j le (eq.symm ▸ seen))
    rw [old j earlier]
  let C := input (trace decideAt)
  have bit (i : Nat) : trace decideAt i 0 ↔ F C (x i) :=
    Iff.of_eq (congrFun (fixed causal i) 0)

  -- The same table must be hit in row 0, then in row 1 beyond x k.
  obtain ⟨hit, k, safe⟩ := works C
  have first : Often (C 0) := by
    intro b
    exact ⟨x b, high b, .inl ⟨rfl, b, rfl⟩⟩
  have second : Often (C 1) := by
    intro b
    obtain ⟨t, large, point, chosen⟩ := hit 0 first b
    obtain ⟨i, rfl⟩ : ∃ i, x i = t := by simpa [C, input] using point
    exact ⟨y i, Nat.le_trans large (Nat.le_of_lt (forward i)),
      .inr ⟨rfl, i, rfl, (bit i).mpr chosen⟩⟩
  obtain ⟨t, large, point, chosen⟩ := hit 1 second (x k)
  obtain ⟨i, rfl, one⟩ : ∃ i, y i = t ∧ trace decideAt i 0 := by
    simpa [C, input] using point
  have late : k ≤ i := Nat.le_of_not_lt (fun lt => Nat.not_lt_of_le large (ordered i k lt).1)
  exact safe (x i) (y i) (Nat.le_trans late (high i)) (pair i).2.1 ((bit i).mp one) chosen

end Masked
