/- Countable diagonal selection. Lean 4.19.0, Init only. -/
set_option autoImplicit false

namespace DiagonalSelection

/-- The replacement row agrees with D before k, then with the specified row. -/
def Patch (A : Nat → Nat → Prop) (D : Nat → Prop) : Prop :=
  ∀ i k, ∃ j, ∀ n, (n < k → (A j n ↔ D n)) ∧ (k ≤ n → (A j n ↔ A i n))

def Covers (B : Nat → Nat → Prop) : Prop :=
  ∃ g : Nat → Nat, (∀ i, ∃ n, g n = i) ∧ (∀ n, B (g n) n)

def Available (B : Nat → Nat → Prop) : Prop :=
  (∀ i k, ∃ n, k ≤ n ∧ B i n) ∧ (∀ n, ∃ i, B i n)

def Disagrees (A : Nat → Nat → Prop) (D : Nat → Prop) (i n : Nat) : Prop :=
  ¬ (A i n ↔ D n)

theorem necessity (A : Nat → Nat → Prop) (D : Nat → Prop) (g : Nat → Nat)
    (hsurj : ∀ i, ∃ n, g n = i) (hdiag : ∀ n, ¬ (A (g n) n ↔ D n))
    (hpatch : Patch A D) : ∀ i k, ∃ n, k ≤ n ∧ ¬ (A i n ↔ D n) := by
  intro i k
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

/-- Greedy matching followed by filling all remaining columns. -/
theorem cover (B : Nat → Nat → Prop)
    (h_row : ∀ i k, ∃ n, k ≤ n ∧ B i n)
    (h_col : ∀ n, ∃ i, B i n) :
    ∃ g : Nat → Nat, (∀ i, ∃ n, g n = i) ∧ (∀ n, B (g n) n) := by
  classical
  let step : Nat → Nat → Nat := fun i k => Classical.choose (h_row i k)
  have h_step : ∀ i k, k ≤ step i k ∧ B i (step i k) :=
    fun i k => Classical.choose_spec (h_row i k)
  let c : Nat → Nat := fun n => Classical.choose (h_col n)
  have h_c : ∀ n, B (c n) n :=
    fun n => Classical.choose_spec (h_col n)
  let x : Nat → Nat := fun i => Nat.rec (step 0 0) (fun j prev => step (j + 1) (prev + 1)) i
  have hx_prop : ∀ i, B i (x i) := by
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


theorem criterion (A : Nat → Nat → Prop) (D : Nat → Prop) (hp : Patch A D) :
    Covers (Disagrees A D) ↔ Available (Disagrees A D) := by
  constructor
  · rintro ⟨g, hs, hd⟩
    exact ⟨necessity A D g hs hd hp, fun n => ⟨g n, hd n⟩⟩
  · exact fun h => cover _ h.1 h.2

/-- Each row is chosen beyond every specified threshold. -/
def Recurrent (B : Nat → Nat → Prop) : Prop :=
  ∃ g : Nat → Nat, (∀ i k, ∃ n, k ≤ n ∧ g n = i) ∧ (∀ n, B (g n) n)

/-- A diagonal enumeration, used only to index repeated requests. -/
def visit : Nat → Nat × Nat
  | 0 => (0, 0)
  | n + 1 =>
    match visit n with
    | (0, b) => (b+1, 0)
    | (a+1, b) => (a, b+1)

theorem along (a b : Nat) (h : ∃ n, visit n = (a+b, 0)) :
    ∃ n, visit n = (a, b) := by
  induction b generalizing a with
  | zero => exact h
  | succ b ih =>
    obtain ⟨n, hn⟩ := ih (a+1) (by rwa [show a+1+b = a+(b+1) by omega])
    exact ⟨n+1, by rw [visit, hn]⟩

theorem visits (a b : Nat) : ∃ n, visit n = (a, b) := by
  apply along
  generalize a + b = m
  induction m with
  | zero => exact ⟨0, rfl⟩
  | succ m ih =>
    obtain ⟨n, hn⟩ := along 0 m (by simpa using ih)
    exact ⟨n+1, by rw [visit, hn]⟩

theorem recurrence (B : Nat → Nat → Prop) :
    Recurrent B ↔ Available B := by
  constructor
  · rintro ⟨g, hr, hg⟩
    refine ⟨?_, fun n => ⟨g n, hg n⟩⟩
    intro i k
    obtain ⟨n, hn, hi⟩ := hr i k
    exact ⟨n, hn, hi ▸ hg n⟩
  · rintro ⟨hr, hc⟩
    let R : Nat → Nat → Prop := fun j n => B (visit j).1 n ∧ (visit j).2 ≤ n
    have rows : ∀ j k, ∃ n, k ≤ n ∧ R j n := by
      intro j k
      obtain ⟨n, hn, hB⟩ := hr (visit j).1 (max k (visit j).2)
      exact ⟨n, by omega, hB, by omega⟩
    have cols : ∀ n, ∃ j, R j n := by
      intro n
      obtain ⟨i, hi⟩ := hc n
      obtain ⟨j, hj⟩ := visits i 0
      exact ⟨j, by simp [R, hj, hi]⟩
    obtain ⟨f, hf, hR⟩ := cover R rows cols
    refine ⟨fun n => (visit (f n)).1, ?_, fun n => (hR n).1⟩
    intro i k
    obtain ⟨j, hj⟩ := visits i k
    obtain ⟨n, hn⟩ := hf j
    have h := (hR n).2
    rw [hn, hj] at h
    exact ⟨n, h, by simp [hn, hj]⟩

/-- Preassigned columns may form any set. -/
theorem extension (B : Nat → Nat → Prop) (S : Nat → Prop) (p : Nat → Nat)
    (hc : ∀ n, ∃ i, B i n) (hp : ∀ n, S n → B (p n) n) :
    (∃ g : Nat → Nat, (∀ n, S n → g n = p n) ∧
      (∀ i k, ∃ n, k ≤ n ∧ g n = i) ∧ (∀ n, B (g n) n)) ↔
    (∀ i k, ∃ n, k ≤ n ∧ ((S n ∧ p n = i) ∨ (¬ S n ∧ B i n))) := by
  let C : Nat → Nat → Prop := fun i n => (S n ∧ p n = i) ∨ (¬ S n ∧ B i n)
  constructor
  · rintro ⟨g, fixed, hr, hg⟩ i k
    obtain ⟨n, hn, he⟩ := hr i k
    refine ⟨n, hn, ?_⟩
    by_cases h : S n
    · exact Or.inl ⟨h, (fixed n h).symm.trans he⟩
    · exact Or.inr ⟨h, he ▸ hg n⟩
  · intro rows
    have cols : ∀ n, ∃ i, C i n := by
      intro n
      by_cases h : S n
      · exact ⟨p n, Or.inl ⟨h, rfl⟩⟩
      · obtain ⟨i, hi⟩ := hc n
        exact ⟨i, Or.inr ⟨h, hi⟩⟩
    obtain ⟨g, hr, hg⟩ := (recurrence C).mpr ⟨rows, cols⟩
    refine ⟨g, ?_, hr, ?_⟩
    · intro n hn
      exact ((hg n).resolve_right (fun h => h.1 hn)).2.symm
    · intro n
      rcases hg n with ⟨h, e⟩ | ⟨_, h⟩
      · rw [← e]
        exact hp n h
      · exact h

/-- Preserve any legal finite prefix while avoiding bounded exclusions in each row.
The exclusion bound may depend on the row. -/
def Robust (B : Nat → Nat → Prop) : Prop :=
  ∀ (C : Nat → Nat → Prop),
    (∀ i n, C i n → B i n) →
    (∀ i, ∃ t, ∀ n, t ≤ n → B i n → C i n) →
    (∀ n, ∃ i, C i n) →
    ∀ (p : Nat → Nat) (m : Nat), (∀ n, n < m → C (p n) n) →
    ∃ g : Nat → Nat, (∀ n, n < m → g n = p n) ∧
      (∀ i k, ∃ n, k ≤ n ∧ g n = i) ∧ (∀ n, C (g n) n)

theorem robustness (B : Nat → Nat → Prop) (hc : ∀ n, ∃ i, B i n) :
    Robust B ↔ Recurrent B := by
  constructor
  · intro h
    obtain ⟨g, _, hr, hg⟩ := h B (fun _ _ x => x)
      (fun _ => ⟨0, fun _ _ x => x⟩) hc (fun _ => 0) 0 (by intro n hn; omega)
    exact ⟨g, hr, hg⟩
  · intro h C _ tails cols p m hp
    have rows : ∀ i k, ∃ n, k ≤ n ∧ C i n := by
      intro i k
      obtain ⟨t, ht⟩ := tails i
      obtain ⟨n, hn, hB⟩ := ((recurrence B).mp h).1 i (max k t)
      exact ⟨n, by omega, ht n (by omega) hB⟩
    obtain ⟨g, hr, hg⟩ := (recurrence C).mpr ⟨rows, cols⟩
    refine ⟨fun n => if n < m then p n else g n, fun n hn => if_pos hn, ?_, ?_⟩
    · intro i k
      obtain ⟨n, hn, he⟩ := hr i (max k m)
      exact ⟨n, by omega, by simp only [if_neg (show ¬ n < m by omega), he]⟩
    · intro n
      by_cases hn : n < m
      · simp only [if_pos hn]
        exact hp n hn
      · simp only [if_neg hn]
        exact hg n

theorem robustDiagonal (A : Nat → Nat → Prop) (D : Nat → Prop) (hp : Patch A D) :
    Covers (Disagrees A D) ↔
      (∀ n, ∃ i, Disagrees A D i n) ∧ Robust (Disagrees A D) := by
  rw [criterion A D hp]
  constructor
  · intro h
    exact ⟨h.2, (robustness _ h.2).mpr ((recurrence _).mpr h)⟩
  · rintro ⟨hc, h⟩
    exact (recurrence _).mp ((robustness _ hc).mp h)

/-- Removing a single row still leaves an option in every column, for a
suitable choice of the row. The remaining relation cannot have a cover. -/
theorem columnDeletion (A : Nat → Nat → Prop) (D : Nat → Prop)
    (hp : Patch A D) (h : Covers (Disagrees A D)) :
    ∃ j, (∀ n, ∃ r, Disagrees A D r n ∧ r ≠ j) ∧
      ¬ Covers (fun r n => Disagrees A D r n ∧ r ≠ j) := by
  obtain ⟨g, _, hg⟩ := h
  obtain ⟨j, hj⟩ := hp (g 0) 1
  have hne : g 0 ≠ j := by
    intro he
    have bad := hg 0
    rw [he] at bad
    exact bad ((hj 0).1 (by decide))
  refine ⟨j, ?_, ?_⟩
  · intro n
    by_cases eq : g n = j
    · have hd := hg n
      rw [eq] at hd
      have hn : 1 ≤ n := Nat.le_of_not_lt (fun hlt => hd ((hj n).1 hlt))
      exact ⟨g 0, fun e => hd (Iff.trans ((hj n).2 hn) e), hne⟩
    · exact ⟨g n, hg n, eq⟩
  · rintro ⟨f, hf, hlegal⟩
    obtain ⟨n, hn⟩ := hf j
    exact (hlegal n).2 hn

/-- A nonvacuous instance with pairwise distinct rows. -/
theorem tailsExample :
    let A : Nat → Nat → Prop := fun i n => i ≤ n
    let D : Nat → Prop := fun _ => False
    Patch A D ∧ Covers (Disagrees A D) ∧
      (∀ i j, (∀ n, A i n ↔ A j n) → i = j) := by
  dsimp only
  refine ⟨?_, ⟨id, fun i => ⟨i, rfl⟩, fun n h => h.mp (Nat.le_refl n)⟩, ?_⟩
  · intro i k
    refine ⟨max i k, ?_⟩
    intro n
    constructor
    · intro h
      exact iff_false_intro (fun e => Nat.not_le_of_lt h (Nat.le_trans (Nat.le_max_right i k) e))
    · intro h
      exact ⟨fun e => Nat.le_trans (Nat.le_max_left i k) e, fun e => Nat.max_le.mpr ⟨e, h⟩⟩
  · intro i j e
    exact Nat.le_antisymm ((e j).mpr (Nat.le_refl j)) ((e i).mp (Nat.le_refl i))

end DiagonalSelection
