/- Negative evidence for separated selection. Lean 4.19.0 with Init only. -/
set_option autoImplicit false
namespace NegativeCells

def total (n : Nat) (f : Nat → Nat) : Nat :=
  match n with
  | 0 => 0
  | m+1 => total m f + f m

theorem constant (n c : Nat) : total n (fun _ => c) = n*c := by
  induction n with
  | zero => simp [total]
  | succ n ih => rw [total, ih, Nat.succ_mul]

theorem monotone (n : Nat) (f g : Nat → Nat) (h : ∀ i, i < n → f i ≤ g i) :
    total n f ≤ total n g := by
  induction n with
  | zero => exact Nat.le_refl _
  | succ n ih =>
    simp only [total]
    exact Nat.add_le_add (ih (fun i hi => h i (by omega))) (h n (by omega))

theorem split (n : Nat) (f g : Nat → Nat) :
    total n (fun i => f i + g i) = total n f + total n g := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [total, ih]
    omega

theorem exchange (n m : Nat) (f : Nat → Nat → Nat) :
    total n (fun i => total m (f i)) = total m (fun j => total n (fun i => f i j)) := by
  induction n with
  | zero => exact ((constant m 0).trans (Nat.mul_zero m)).symm
  | succ n ih =>
    rw [total, ih]
    exact (split m (fun j => total n (fun i => f i j)) (f n)).symm

def flag (xs : List Nat) (j : Nat) : Nat := if j ∈ xs then 1 else 0

theorem point (i n : Nat) :
    total n (fun j => if j = i then 1 else 0) = if i < n then 1 else 0 := by
  induction n with
  | zero => simp [total]
  | succ n ih =>
    rw [total, ih]
    split <;> split <;> split <;> omega

theorem bound (xs : List Nat) (n : Nat) : total n (flag xs) ≤ xs.length := by
  induction xs with
  | nil =>
    have e : flag [] = fun _ => 0 := by funext j; simp [flag]
    simp [e, constant]
  | cons i xs ih =>
    have h := monotone n (flag (i::xs))
      (fun j => flag xs j + (if j = i then 1 else 0)) (by
        intro j _
        simp only [flag, List.mem_cons]
        by_cases hi : j = i
        · simp [hi]
        · simp [hi])
    rw [split, point] at h
    simp only [List.length_cons]
    split at h <;> omega

theorem cover (r a b : Nat) (L R : Nat → List Nat)
    (left : ∀ i, i < r → (L i).length ≤ a)
    (right : ∀ j, j < r → (R j).length ≤ b)
    (edges : ∀ i j, i < r → j < r → j ∈ L i ∨ i ∈ R j) :
    r ≤ a + b := by
  have one : ∀ i j, i < r → j < r → 1 ≤ flag (L i) j + flag (R j) i := by
    intro i j hi hj
    rcases edges i j hi hj with h | h <;> simp [flag, h]
  have cnt := monotone r (fun _ => r*1)
    (fun i => total r (flag (L i)) + total r (fun j => flag (R j) i)) (by
      intro i hi
      change r*1 ≤ total r (flag (L i)) + total r (fun j => flag (R j) i)
      rw [← constant, ← split]
      exact monotone _ _ _ (fun j hj => one i j hi hj))
  rw [Nat.mul_one, constant, split, exchange r r (fun i j => flag (R j) i)] at cnt
  have hL := monotone r (fun i => total r (flag (L i))) (fun _ => a)
    (fun i hi => Nat.le_trans (bound (L i) r) (left i hi))
  have hR := monotone r (fun j => total r (flag (R j))) (fun _ => b)
    (fun j hj => Nat.le_trans (bound (R j) r) (right j hj))
  rw [constant] at hL hR
  have final := Nat.le_trans cnt (Nat.add_le_add hL hR)
  rw [← Nat.mul_add] at final
  cases r with
  | zero => exact Nat.zero_le _
  | succ n => exact Nat.le_of_mul_le_mul_left final (Nat.succ_pos _)

abbrev Cell := Nat × Nat
abbrev Table := Cell → Prop
abbrev Rule := Table → Nat → Prop

def Hits (S : Rule) (r : Nat) : Prop :=
  ∀ (A : Table) (i : Nat), i < r → (∀ b, ∃ t, b ≤ t ∧ A (i,t)) →
    ∃ t, A (i,t) ∧ S A t

def Separated (S : Rule) : Prop := ∀ A t, S A t → ¬ S A (t+1)

/- All original true cells may be retained as positive evidence. -/
def Certificates (S : Rule) (k : Nat → Nat) : Prop :=
  ∀ A t, S A t → ∃ z : List Cell, z.length ≤ k t ∧ (∀ c ∈ z, ¬ A c) ∧
    ∀ B : Table, (∀ c, A c → B c) → (∀ c ∈ z, ¬ B c) → S B t

def Possible (S : Rule) (i t : Nat) : Prop :=
  ∃ A : Table, (∀ c, A c → c.1 = i) ∧ A (i,t) ∧ S A t

theorem cofinite {S : Rule} {r : Nat} (h : Hits S r) (i : Nat) (hi : i < r) :
    ∃ N, ∀ t, N ≤ t → Possible S i t := by
  let A : Table := fun c => c.1 = i ∧ ¬ Possible S i c.2
  apply Classical.byContradiction
  intro no
  have u : ∀ b, ∃ t, b ≤ t ∧ A (i,t) := by
    intro b
    apply Classical.byContradiction
    intro empty
    apply no
    refine ⟨b, ?_⟩
    intro t ht
    apply Classical.byContradiction
    intro imp
    exact empty ⟨t, ht, rfl, imp⟩
  obtain ⟨t, ht, st⟩ := h A i hi u
  exact ht.2 ⟨A, fun _ hc => hc.1, ht, st⟩

theorem common (S : Rule) (r : Nat) (h : Hits S r) :
    ∃ N, ∀ t, N ≤ t → ∀ i, i < r → Possible S i t := by
  induction r with
  | zero => exact ⟨0, fun _ _ _ hi => False.elim (Nat.not_lt_zero _ hi)⟩
  | succ r ih =>
    obtain ⟨a, ha⟩ := ih (fun A i hi => h A i (by omega))
    obtain ⟨b, hb⟩ := cofinite h r (Nat.lt_succ_self _)
    refine ⟨max a b, ?_⟩
    intro t ht i hi
    by_cases e : i = r
    · subst i; exact hb t (by omega)
    · exact ha t (by omega) i (by omega)

def Block (S : Rule) (i t : Nat) (xs : List Nat) : Prop :=
  ∃ A : Table, (∀ c, A c → c.1 = i) ∧
    ∀ B : Table, (∀ c, A c → B c) → (∀ c, B c → ¬ A c → ¬ c.1 ∈ xs) → S B t

theorem reduce {S : Rule} {k : Nat → Nat} (cert : Certificates S k)
    {t i : Nat} (can : Possible S i t) :
    ∃ xs : List Nat, xs.length ≤ k t ∧ Block S i t xs := by
  obtain ⟨A, row, _, sel⟩ := can
  obtain ⟨z, short, absent, force⟩ := cert A t sel
  refine ⟨z.map Prod.fst, by rw [List.length_map]; exact short, A, row, ?_⟩
  intro B keep fresh
  apply force B keep
  intro c hz hb
  exact fresh c hb (absent c hz) (List.mem_map.mpr ⟨c,hz,rfl⟩)

theorem clash {S : Rule} (sep : Separated S)
    {t i j : Nat} {xs ys : List Nat} (l : Block S i t xs) (r : Block S j (t+1) ys) :
    j ∈ xs ∨ i ∈ ys := by
  obtain ⟨A, ai, left⟩ := l
  obtain ⟨B, bj, right⟩ := r
  by_cases e : j ∈ xs
  · exact Or.inl e
  by_cases f : i ∈ ys
  · exact Or.inr f
  let U : Table := fun c => A c ∨ B c
  have first := left U (fun _ h => Or.inl h) (by
    intro c hc hn
    rw [bj c (Or.resolve_left hc hn)]
    exact e)
  have second := right U (fun _ h => Or.inr h) (by
    intro c hc hn
    rw [ai c (Or.resolve_right hc hn)]
    exact f)
  exact False.elim (sep U t first second)

theorem blocks {S : Rule} {k : Nat → Nat} (cert : Certificates S k)
    {t r : Nat} (can : ∀ i, i < r → Possible S i t) :
    ∃ L : Nat → List Nat, ∀ i, i < r → (L i).length ≤ k t ∧ Block S i t (L i) := by
  have ex : ∀ i, ∃ xs : List Nat, i < r → xs.length ≤ k t ∧ Block S i t xs := by
    intro i
    by_cases lt : i < r
    · obtain ⟨xs, spec⟩ := reduce cert (can i lt)
      exact ⟨xs, fun _ => spec⟩
    · exact ⟨[], fun h => False.elim (lt h)⟩
  exact ⟨fun i => Classical.choose (ex i), fun i => Classical.choose_spec (ex i)⟩

theorem adjacent {S : Rule} {k : Nat → Nat} {r : Nat}
    (h : Hits S r) (sep : Separated S) (cert : Certificates S k) :
    ∃ N, ∀ t, N ≤ t → r ≤ k t + k (t+1) := by
  obtain ⟨N, hn⟩ := common S r h
  refine ⟨N, ?_⟩
  intro t ht
  obtain ⟨L, hl⟩ := blocks cert (hn t ht)
  obtain ⟨R, hr⟩ := blocks cert (hn (t+1) (by omega))
  exact cover r _ _ L R (fun i hi => (hl i hi).1) (fun j hj => (hr j hj).1)
    (fun i j hi hj => clash sep (hl i hi).2 (hr j hj).2)

theorem finiteRows {S : Rule} {k r : Nat} (h : Hits S r) (sep : Separated S)
    (cert : Certificates S (fun _ => k)) : r ≤ 2*k := by
  obtain ⟨N, hn⟩ := adjacent h sep cert
  rw [Nat.two_mul]
  exact hn N (Nat.le_refl _)

theorem unbounded {S : Rule} {k : Nat → Nat} (h : ∀ r, Hits S r) (sep : Separated S)
    (cert : Certificates S k) : ∀ r, ∃ N, ∀ t, N ≤ t → r ≤ k t + k (t+1) :=
  fun r => adjacent (h r) sep cert

theorem impossible {S : Rule} (h : ∀ r, Hits S r) (sep : Separated S) (k : Nat) :
    ¬ Certificates S (fun _ => k) := by
  intro cert
  exact Nat.not_succ_le_self _ (finiteRows (h (2*k+1)) sep cert)

theorem zeroPersists {S : Rule} {k : Nat → Nat} (cert : Certificates S k)
    {A B : Table} {t : Nat} (zero : k t = 0)
    (keep : ∀ c, A c → B c) (selected : S A t) : S B t := by
  obtain ⟨z, short, _, force⟩ := cert A t selected
  cases z with
  | nil => exact force B keep (by simp)
  | cons c cs => simp [zero] at short

theorem eventuallyPositive {S : Rule} {k : Nat → Nat}
    (h : Hits S 2 ∧ Separated S ∧ Certificates S k) :
    ∃ N, ∀ t, N ≤ t → 0 < k t := by
  obtain ⟨hit, sep, cert⟩ := h
  let A : Table := fun c => c.1 = 0 ∧ k c.2 = 0
  have tail : ∃ N, ∀ t, N ≤ t → k t = 0 → S A t := by
    let C : Table := fun c => A c ∧ ¬ S A c.2
    apply Classical.byContradiction
    intro no
    have row : ∀ b, ∃ t, b ≤ t ∧ C (0,t) := by
      intro b
      apply Classical.byContradiction
      intro empty
      apply no
      refine ⟨b, ?_⟩
      intro t ht zero
      apply Classical.byContradiction
      intro missed
      exact empty ⟨t, ht, ⟨rfl, zero⟩, missed⟩
    obtain ⟨t, hc, selected⟩ := hit C 0 (by omega) row
    exact hc.2 (zeroPersists cert hc.1.2 (fun _ hx => hx.1) selected)
  obtain ⟨N, allLate⟩ := tail
  apply Classical.byContradiction
  intro no
  have zeros : ∀ b, ∃ t, b ≤ t ∧ k t = 0 := by
    intro b
    apply Classical.byContradiction
    intro empty
    apply no
    exact ⟨b, fun t ht => Nat.pos_of_ne_zero (fun hz => empty ⟨t, ht, hz⟩)⟩
  let T : Nat → Prop := fun t => k t = 0 ∧ S A t
  let B : Table := fun c => A c ∨ (c.1 = 1 ∧ ∃ t, T t ∧ c.2 = t+1)
  have row : ∀ b, ∃ u, b ≤ u ∧ B (1,u) := by
    intro b
    obtain ⟨t, ht, zero⟩ := zeros (max b N)
    exact ⟨t+1, by omega, Or.inr ⟨rfl, t, ⟨zero, allLate t (by omega) zero⟩, rfl⟩⟩
  obtain ⟨u, hu, selected⟩ := hit B 1 (by omega) row
  rcases hu with old | ⟨_, t, ⟨zero, chosen⟩, eq⟩
  · exact Nat.one_ne_zero old.1
  · change u = t+1 at eq
    rw [eq] at selected
    exact sep B t (zeroPersists cert zero (fun _ hx => Or.inl hx) chosen) selected

def alternatingBudget (t : Nat) : Nat :=
  if t % 2 = 0 then 0 else t / 2 + 1

theorem alternatingValues (m : Nat) :
    alternatingBudget (2*m) = 0 ∧ alternatingBudget (2*m+1) = m+1 := by
  unfold alternatingBudget
  constructor <;> split <;> omega

theorem adjacentNotSufficient :
    (∀ r, ∃ N, ∀ t, N ≤ t → r ≤ alternatingBudget t + alternatingBudget (t+1)) ∧
    ¬ ∃ S : Rule, Hits S 2 ∧ Separated S ∧ Certificates S alternatingBudget := by
  constructor
  · intro r
    refine ⟨2*r, ?_⟩
    intro t ht
    unfold alternatingBudget
    split <;> split <;> omega
  · rintro ⟨S, h⟩
    obtain ⟨N, hn⟩ := eventuallyPositive h
    have bad := hn (2*N) (by omega)
    rw [(alternatingValues N).1] at bad
    exact Nat.lt_irrefl _ bad

end NegativeCells
