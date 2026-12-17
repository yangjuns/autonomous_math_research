set_option autoImplicit false

namespace UnaryAudit

theorem diagonal :
    ∀ (D : Nat → Prop) (E : Nat → Nat → Prop), (∀ n, Not (E n n) ↔ D n) → Not (∃ i, ∀ n, E i n ↔ D n) := fun _ E hD hE => Exists.elim hE (fun i hi => (fun hnot : Not (E i i) => hnot (Iff.mpr (hi i) (Iff.mp (hD i) hnot))) (fun he : E i i => Iff.mpr (hD i) (Iff.mp (hi i) he) he))
#print axioms diagonal

theorem noEventualAgreement :
    ∀ (D : Nat → Prop) (E : Nat → Nat → Prop), (∀ i k, ∃ n, k ≤ n ∧ Not (E i n ↔ D n)) → Not (∃ i, ∃ k, ∀ n, k ≤ n → (E i n ↔ D n)) := fun _ _ h hex => Exists.elim hex (fun i hex2 => Exists.elim hex2 (fun k hk => Exists.elim (h i k) (fun n hn => And.right hn (hk n (And.left hn)))))
#print axioms noEventualAgreement

theorem arbitraryPositions :
    ∀ (D : Nat → Prop) (E : Nat → Nat → Prop) (f : Nat → Nat), (∀ i, D (f i) ↔ Not (E i (f i))) → Not (∃ i, ∀ n, D n ↔ E i n) := fun (D : Nat → Prop) (E : Nat → Nat → Prop) (f : Nat → Nat) (h : ∀ i, D (f i) ↔ Not (E i (f i))) (ex : ∃ i, ∀ n, D n ↔ E i n) => Exists.elim ex (fun i hi => (fun hne : Not (E i (f i)) => hne (Iff.mp (hi (f i)) (Iff.mpr (h i) hne))) (fun he : E i (f i) => (Iff.mp (h i) (Iff.mpr (hi (f i)) he)) he))
#print axioms arbitraryPositions

theorem necessity :
    ∀ (A : Nat → Nat → Prop) (D : Nat → Prop) (g : Nat → Nat), (∀ i, ∃ n, g n = i) → (∀ n, Not (A (g n) n ↔ D n)) → (∀ i k, ∃ j, ∀ n, (n < k → (A j n ↔ D n)) ∧ (k ≤ n → (A j n ↔ A i n))) → (∀ i k, ∃ n, k ≤ n ∧ Not (A i n ↔ D n)) := by
  intro A D g hsurj hdiag hpatch i k
  rcases hpatch i k with ⟨j, hj⟩
  rcases hsurj j with ⟨n, hn⟩
  have hgn : Not (A j n ↔ D n) := by
    rw [← hn]
    exact hdiag n
  by_cases hlt : n < k
  · exfalso
    exact hgn ((hj n).1 hlt)
  · have hle : k ≤ n := Nat.le_of_not_lt hlt
    refine ⟨n, hle, ?_⟩
    intro heq
    apply hgn
    exact Iff.trans ((hj n).2 hle) heq
#print axioms necessity

theorem sufficiency :
    ∀ (A : Nat → Nat → Prop) (D : Nat → Prop), (∀ i k, ∃ n, k ≤ n ∧ Not (A i n ↔ D n)) → (∀ n, ∃ i, Not (A i n ↔ D n)) → ∃ g : Nat → Nat, (∀ i, ∃ n, g n = i) ∧ (∀ n, Not (A (g n) n ↔ D n)) := by
  classical
  intro A D h_row h_col
  let step : Nat → Nat → Nat := fun i k => Classical.choose (h_row i k)
  have h_step : ∀ i k, k ≤ step i k ∧ ¬ (A i (step i k) ↔ D (step i k)) :=
    fun i k => Classical.choose_spec (h_row i k)
  let c : Nat → Nat := fun n => Classical.choose (h_col n)
  have h_c : ∀ n, ¬ (A (c n) n ↔ D n) :=
    fun n => Classical.choose_spec (h_col n)
  let x : Nat → Nat := fun i => Nat.rec (step 0 0) (fun j prev => step (j + 1) (prev + 1)) i
  have hx_prop : ∀ i, ¬ (A i (x i) ↔ D (x i)) := by
    intro i
    cases i with
    | zero => exact (h_step 0 0).2
    | succ j => exact (h_step (j + 1) (x j + 1)).2
  have hx_step : ∀ j, x j < x (j + 1) := by
    intro j
    exact (h_step (j + 1) (x j + 1)).1
  have hx_lt : ∀ i j, i < j → x i < x j := by
    intro i j hlt
    induction j with
    | zero => omega
    | succ j ih =>
      have h_cases : i < j ∨ i = j := by omega
      cases h_cases with
      | inl h =>
        have h1 : x i < x j := ih h
        have h2 : x j < x (j + 1) := hx_step j
        omega
      | inr h =>
        subst h
        exact hx_step i
  have hx_inj : ∀ i j, x i = x j → i = j := by
    intro i j heq
    have h_tri : i < j ∨ i = j ∨ j < i := by omega
    cases h_tri with
    | inl h =>
      have : x i < x j := hx_lt i j h
      omega
    | inr h =>
      cases h with
      | inl h => exact h
      | inr h =>
        have : x j < x i := hx_lt j i h
        omega
  let g : Nat → Nat := fun n =>
    if h : ∃ i, x i = n then Classical.choose h else c n
  refine ⟨g, ?_, ?_⟩
  · intro i
    refine ⟨x i, ?_⟩
    have hex : ∃ j, x j = x i := ⟨i, rfl⟩
    have hg : g (x i) = Classical.choose hex := dif_pos hex
    have hspec : x (Classical.choose hex) = x i := Classical.choose_spec hex
    rw [hg]
    exact hx_inj _ _ hspec
  · intro n
    by_cases hex : ∃ i, x i = n
    · have hg : g n = Classical.choose hex := dif_pos hex
      have hspec : x (Classical.choose hex) = n := Classical.choose_spec hex
      rw [hg]
      have disagrees := hx_prop (Classical.choose hex)
      rw [hspec] at disagrees
      exact disagrees
    · have hg : g n = c n := dif_neg hex
      rw [hg]
      exact h_c n
#print axioms sufficiency

end UnaryAudit
