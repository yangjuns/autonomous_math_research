/- Audit of the sparse-row argument. Only the combinatorial implication is checked. -/
set_option autoImplicit false
namespace SparseWitness

def Unbounded (P : Nat → Prop) : Prop := ∀ k, ∃ n, k ≤ n ∧ P n

/-- Every list of distinct selected positions up to and including N fits the budget. -/
def Within (P : Nat → Prop) (b : Nat → Nat) : Prop :=
  ∀ (N : Nat) (xs : List Nat), xs.Nodup → (∀ n ∈ xs, n ≤ N ∧ P n) → xs.length ≤ b N

def First (P : Nat → Prop) (t n : Nat) : Prop :=
  t ≤ n ∧ P n ∧ ∀ m, t ≤ m → m < n → ¬ P m

/-- The test for n inspects only requests s < b n and row entries up to n. -/
def Selected (C : Nat → Nat → Prop) (r t b : Nat → Nat) (n : Nat) : Prop :=
  ∃ s, s < b n ∧ First (C (r s)) (t s) n

def Schedule (r t b : Nat → Nat) : Prop :=
  (∀ N s, t s ≤ N → s < b N) ∧ (∀ i k, ∃ s, r s = i ∧ k ≤ t s)

theorem firstExists (P : Nat → Prop) (t N : Nat)
    (h : ∃ n, n ≤ N ∧ t ≤ n ∧ P n) : ∃ n, First P t n := by
  induction N with
  | zero =>
    obtain ⟨n, hn, ht, hp⟩ := h
    exact ⟨n, ht, hp, fun _ _ hlt => by omega⟩
  | succ N ih =>
    by_cases earlier : ∃ n, n ≤ N ∧ t ≤ n ∧ P n
    · exact ih earlier
    · obtain ⟨n, hn, ht, hp⟩ := h
      exact ⟨n, ht, hp, fun m hm hlt hP => earlier ⟨m, by omega, hm, hP⟩⟩

theorem firstUnique {P : Nat → Prop} {t n m : Nat}
    (h : First P t n) (g : First P t m) : n = m := by
  exact Nat.le_antisymm (Nat.le_of_not_lt fun e => h.2.2 m g.1 e g.2.1)
    (Nat.le_of_not_lt fun e => g.2.2 n h.1 e h.2.1)

theorem countByRequests (R : Nat → Nat → Prop)
    (single : ∀ s n m, R s n → R s m → n = m)
    (xs slots : List Nat) (unique : xs.Nodup)
    (cover : ∀ n ∈ xs, ∃ s ∈ slots, R s n) : xs.length ≤ slots.length := by
  induction xs generalizing slots with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨s, hs, hx⟩ := cover x (by simp)
    obtain ⟨fresh, tail⟩ := List.nodup_cons.mp unique
    have rest : ∀ n ∈ xs, ∃ k ∈ slots.erase s, R k n := by
      intro n hn
      obtain ⟨k, hk, hkn⟩ := cover n (List.mem_cons_of_mem _ hn)
      have ne : k ≠ s := by
        intro e
        subst k
        exact fresh ((single s n x hkn hx) ▸ hn)
      exact ⟨k, (List.mem_erase_of_ne ne).mpr hk, hkn⟩
    have bound := ih (slots.erase s) tail rest
    rw [List.length_erase_of_mem hs] at bound
    have pos : slots.length > 0 := List.length_pos_of_mem hs
    rw [List.length_cons]
    omega

theorem prefixBound (C : Nat → Nat → Prop) (r t b : Nat → Nat)
    (hc : ∀ N s, t s ≤ N → s < b N) : Within (Selected C r t b) b := by
  intro N xs nd items
  let R := fun s n => First (C (r s)) (t s) n
  have cover : ∀ n ∈ xs, ∃ s ∈ List.range (b N), R s n := by
    intro n hn
    obtain ⟨le, s, _, hf⟩ := items n hn
    exact ⟨s, List.mem_range.mpr (hc N s (Nat.le_trans hf.1 le)), hf⟩
  simpa only [List.length_range] using
    countByRequests R (fun _ _ _ => firstUnique) xs (List.range (b N)) nd cover

theorem recurringHits (C : Nat → Nat → Prop) (r t b : Nat → Nat)
    (hs : Schedule r t b) (i : Nat) (hi : Unbounded (C i)) :
    Unbounded (fun n => C i n ∧ Selected C r t b n) := by
  intro k
  obtain ⟨s, e, le⟩ := hs.2 i k
  obtain ⟨N, hN, hC⟩ := hi (t s)
  obtain ⟨n, first⟩ := firstExists (C i) (t s) N ⟨N, Nat.le_refl _, hN, hC⟩
  refine ⟨n, Nat.le_trans le first.1, first.2.1, s, hs.1 n s first.1, ?_⟩
  rwa [e]

/-- The hypothesis is required only for rows within b. There is no global error bound. -/
def Reliable (A C : Nat → Nat → Prop) (b : Nat → Nat) : Prop :=
  ∀ i, Within (A i) b →
    Unbounded (C i) ∧ ∃ cutoff, ∀ n, cutoff ≤ n → C i n → ¬ A i n

theorem escapes (A C : Nat → Nat → Prop) (r t b : Nat → Nat)
    (hs : Schedule r t b) (hr : Reliable A C b) :
    ¬ ∃ i, ∀ n, A i n ↔ Selected C r t b n := by
  rintro ⟨i, row⟩
  have bounded : Within (A i) b := by
    intro N xs nd h
    apply prefixBound C r t b hs.1 N xs nd
    intro n hn
    exact ⟨(h n hn).1, (row n).mp (h n hn).2⟩
  obtain ⟨unb, k, sound⟩ := hr i bounded
  obtain ⟨n, hn, hc, picked⟩ := recurringHits C r t b hs i unb k
  exact sound n hn hc ((row n).mpr picked)

/- Enumeration reused from Lean Complexity Notes v1.5.0, diagonal/Main.lean. -/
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

theorem coordinates (s : Nat) : (visit s).1 ≤ s ∧ (visit s).2 ≤ s := by
  induction s with
  | zero => exact ⟨Nat.le_refl 0, Nat.le_refl 0⟩
  | succ s ih =>
    rw [visit]
    cases h : visit s with
    | mk a b =>
      rw [h] at ih
      cases a <;> simp only at ih ⊢ <;> omega

def row (s : Nat) : Nat := (visit s).1
def threshold (s : Nat) : Nat := 2 ^ (s + 1)

theorem logSchedule : Schedule row threshold Nat.log2 := by
  constructor
  · intro N s h
    have pos : 1 ≤ threshold s := Nat.one_le_two_pow
    have nz : N ≠ 0 := by omega
    exact (Nat.le_log2 nz).mpr h
  · intro i k
    obtain ⟨s, hs⟩ := visits i k
    have lower := (coordinates s).2
    rw [hs] at lower
    exact ⟨s, by rw [row, hs], Nat.le_trans lower (Nat.le_trans (Nat.le_succ s)
      (Nat.le_of_lt (Nat.lt_two_pow_self)))⟩

/-- Finite lookback for the logarithmic request schedule. -/
theorem locality (C D : Nat → Nat → Prop) (n : Nat)
    (agree : ∀ i, i < n.log2 → ∀ m, m ≤ n → (C i m ↔ D i m)) :
    Selected C row threshold Nat.log2 n ↔ Selected D row threshold Nat.log2 n := by
  have transfer : ∀ E F : Nat → Nat → Prop,
      (∀ i, i < n.log2 → ∀ m, m ≤ n → (E i m ↔ F i m)) →
      Selected E row threshold Nat.log2 n → Selected F row threshold Nat.log2 n := by
    rintro E F h ⟨s, hs, ht, hn, least⟩
    have he := h (row s) (Nat.lt_of_le_of_lt (coordinates s).1 hs)
    exact ⟨s, hs, ht, (he n (Nat.le_refl n)).mp hn,
      fun m low lt hm => least m low lt ((he m (Nat.le_of_lt lt)).mpr hm)⟩
  exact ⟨transfer C D agree, transfer D C (fun i hi m hm => (agree i hi m hm).symm)⟩

theorem logDiagonal (A C : Nat → Nat → Prop) (hr : Reliable A C Nat.log2) :
    let S := Selected C row threshold Nat.log2
    Within S Nat.log2 ∧
    (∀ i, Unbounded (C i) → Unbounded (fun n => C i n ∧ S n)) ∧
    ¬ ∃ i, ∀ n, A i n ↔ S n :=
  ⟨prefixBound C _ _ _ logSchedule.1, recurringHits C _ _ _ logSchedule, escapes A C _ _ _ logSchedule hr⟩

end SparseWitness
