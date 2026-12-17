/- Lean 4.19.0. Only the implicit prelude (Init) is used. -/
namespace GuardCover

abbrev Input := Nat → Bool
abbrev Lit := Nat × Bool
abbrev Formula := List (List Lit)

inductive Tree where
  | leaf
  | ask (v : Nat) (left right : Tree)

def path : Tree → Input → List Nat
  | .leaf, _ => []
  | .ask v l r, x => v :: (if x v then path r x else path l x)

def height : Tree → Nat
  | .leaf => 0
  | .ask _ l r => max (height l) (height r) + 1

theorem path_le (t : Tree) (x : Input) : (path t x).length ≤ height t := by
  induction t with
  | leaf => exact Nat.le_refl 0
  | ask v l r il ir =>
    simp only [path, height, List.length_cons]
    split <;> omega

/-- Every triple of positions must lose a variable, unless a queried
literal already satisfies the clause. The Boolean field is the satisfying bit. -/
def Reduces (F : Formula) (x : Input) (q : List Nat) : Prop :=
  ∀ C ∈ F, ∀ a b c rest, C.Perm (a :: b :: c :: rest) →
    (a.1 ∈ q ∨ b.1 ∈ q ∨ c.1 ∈ q) ∨
    ∃ p ∈ C, p.1 ∈ q ∧ x p.1 = p.2

def Covers (F : Formula) (rows : List Input) : Prop :=
  ∀ C ∈ F, ∀ a b c rest, C.Perm (a :: b :: c :: rest) →
    ∃ x ∈ rows, ∀ p ∈ rest, x p.1 ≠ p.2

theorem flatten_bound (rows : List Input) (tail : Input → List Nat) (d : Nat)
    (bound : ∀ x, (tail x).length ≤ d) :
    (rows.flatMap tail).length ≤ rows.length * d := by
  induction rows with
  | nil => simp
  | cons x xs ih =>
    simp only [List.flatMap_cons, List.length_append, List.length_cons, Nat.succ_mul]
    have := bound x
    omega

theorem fixed_of_cover (F : Formula) (rows : List Input) (t : Tree) (h : Nat)
    (pos : 0 < h) (depth : height t ≤ h)
    (good : ∀ x, Reduces F x (path t x)) (cover : Covers F rows) :
    ∃ q : List Nat, q.length ≤ 1 + rows.length * (h - 1) ∧ ∀ y, Reduces F y q := by
  cases t with
  | leaf => exact ⟨[], Nat.zero_le _, good⟩
  | ask v l r =>
    let tail := fun x : Input => if x v then path r x else path l x
    have bound : ∀ x, (tail x).length ≤ h - 1 := by
      intro x
      have hp := Nat.le_trans (path_le (.ask v l r) x) depth
      change (v :: tail x).length ≤ h at hp
      rw [List.length_cons] at hp
      omega
    let q := v :: rows.flatMap tail
    refine ⟨q, ?_, ?_⟩
    · change (rows.flatMap tail).length + 1 ≤ _
      have := flatten_bound rows tail (h - 1) bound
      omega
    intro y C hc a b c rest perm
    left
    obtain ⟨x, hx, hf⟩ := cover C hc a b c rest perm
    have sub : ∀ u ∈ path (.ask v l r) x, u ∈ q := by
      intro u hu
      change u ∈ v :: tail x at hu
      rcases List.mem_cons.mp hu with e | e
      · exact List.mem_cons.mpr (.inl e)
      · exact List.mem_cons.mpr (.inr (List.mem_flatMap.mpr ⟨x, hx, e⟩))
    rcases good x C hc a b c rest perm with (ha | hb | hd) | ⟨p, hp, hit, sat⟩
    · exact .inl (sub _ ha)
    · exact .inr (.inl (sub _ hb))
    · exact .inr (.inr (sub _ hd))
    · have m := perm.mem_iff.mp hp
      simp only [List.mem_cons] at m
      rcases m with rfl | rfl | rfl | member
      · exact .inl (sub _ hit)
      · exact .inr (.inl (sub _ hit))
      · exact .inr (.inr (sub _ hit))
      · exact False.elim (hf p member sat)

def entry (r : Fin 5) (i : Fin 4) : Bool := decide (r.val = 0 ∨ r.val = i.val + 1)

theorem pair (i j : Fin 4) (a b : Bool) (ok : i = j → a = b) :
    ∃ r : Fin 5, entry r i = a ∧ entry r j = b := by
  cases a <;> cases b
  · by_cases h : i.val = 0 ∨ j.val = 0
    · by_cases k : i.val = 1 ∨ j.val = 1
      · exact ⟨3, by simp [entry]; omega⟩
      · exact ⟨2, by simp [entry]; omega⟩
    · exact ⟨1, by simp [entry]; omega⟩
  · have hn : i ≠ j := by intro e; cases ok e
    exact ⟨j.succ, by simp [entry]; omega⟩
  · have hn : i ≠ j := by intro e; cases ok e
    exact ⟨i.succ, by simp [entry]; omega⟩
  · exact ⟨0, by simp [entry]⟩

abbrev Color := Nat → Option (Fin 4)

def demand (phase : Input) (p : Lit) : Bool := p.2 == phase p.1

/-- Uncolored variables are constant. Colored variables may share a column
even within a clause if the required bits agree after changing phase. -/
structure Compatible (F : Formula) (color : Color) (phase : Input) : Prop where
  width : ∀ C ∈ F, C.length ≤ 5
  constant : ∀ C ∈ F, 4 ≤ C.length → ∀ p ∈ C, color p.1 = none → phase p.1 ≠ p.2
  agree : ∀ C ∈ F, C.length = 5 → ∀ p ∈ C, ∀ q ∈ C, ∀ i : Fin 4,
    color p.1 = some i → color q.1 = some i → demand phase p = demand phase q

def test (color : Color) (phase : Input) (r : Fin 5) (v : Nat) : Bool :=
  match color v with
  | none => phase v
  | some i => phase v != entry r i

theorem flip_false : ∀ a b c : Bool, c = (b == a) → (a != c) ≠ b := by decide

theorem test_pair (F : Formula) (color : Color) (phase : Input)
    (ok : Compatible F color phase) (C : List Lit) (hc : C ∈ F)
    (long : 4 ≤ C.length) (p q : Lit) (hp : p ∈ C) (hq : q ∈ C)
    (size : p = q ∨ C.length = 5) :
    ∃ r : Fin 5, test color phase r p.1 ≠ p.2 ∧ test color phase r q.1 ≠ q.2 := by
  have cp := ok.constant C hc long p hp
  have cq := ok.constant C hc long q hq
  cases ep : color p.1 with
  | none =>
    cases eq : color q.1 with
    | none => exact ⟨0, by simpa [test, ep, eq] using And.intro (cp ep) (cq eq)⟩
    | some j =>
      obtain ⟨r, h, _⟩ := pair j j (demand phase q) (demand phase q) (fun _ => rfl)
      exact ⟨r, by simpa [test, ep] using cp ep,
        by simpa [test, eq] using flip_false (phase q.1) q.2 _ h⟩
  | some i =>
    cases eq : color q.1 with
    | none =>
      obtain ⟨r, h, _⟩ := pair i i (demand phase p) (demand phase p) (fun _ => rfl)
      exact ⟨r, by simpa [test, ep] using flip_false (phase p.1) p.2 _ h,
        by simpa [test, eq] using cq eq⟩
    | some j =>
      have same : i = j → demand phase p = demand phase q := by
        intro e
        subst j
        rcases size with e | five
        · rw [e]
        · exact ok.agree C hc five p hp q hq i ep eq
      obtain ⟨r, h, k⟩ := pair i j _ _ same
      exact ⟨r, by simpa [test, ep] using flip_false (phase p.1) p.2 _ h,
        by simpa [test, eq] using flip_false (phase q.1) q.2 _ k⟩

def fiveRows (color : Color) (phase : Input) : List Input :=
  [test color phase 0, test color phase 1, test color phase 2,
   test color phase 3, test color phase 4]

theorem five_cover (F : Formula) (color : Color) (phase : Input)
    (ok : Compatible F color phase) : Covers F (fiveRows color phase) := by
  have mem : ∀ r, test color phase r ∈ fiveRows color phase := by
    intro r
    have : r = 0 ∨ r = 1 ∨ r = 2 ∨ r = 3 ∨ r = 4 := by omega
    rcases this with rfl | rfl | rfl | rfl | rfl <;> simp [fiveRows]
  intro C hc a b c rest perm
  have len := perm.length_eq
  simp only [List.length_cons] at len
  have width := ok.width C hc
  match rest with
  | [] => exact ⟨_, mem 0, by simp⟩
  | [p] =>
    have hp : p ∈ C := perm.mem_iff.mpr (by simp)
    obtain ⟨r, h, _⟩ := test_pair F color phase ok C hc (by simp at len; omega)
      p p hp hp (.inl rfl)
    exact ⟨_, mem r, by simpa using h⟩
  | p :: q :: tail =>
    simp only [List.length_cons] at len
    have hp : p ∈ C := perm.mem_iff.mpr (by simp)
    have hq : q ∈ C := perm.mem_iff.mpr (by simp)
    obtain ⟨r, h, k⟩ := test_pair F color phase ok C hc (by omega)
      p q hp hq (.inr (by omega))
    have empty : tail = [] := List.eq_nil_of_length_eq_zero (by omega)
    subst tail
    exact ⟨_, mem r, by simpa using And.intro h k⟩

theorem signed_four (F : Formula) (color : Color) (phase : Input)
    (ok : Compatible F color phase) (t : Tree) (h : Nat)
    (pos : 0 < h) (depth : height t ≤ h) (good : ∀ x, Reduces F x (path t x)) :
    ∃ q : List Nat, q.length ≤ 5 * h - 4 ∧ ∀ y, Reduces F y q := by
  obtain ⟨q, len, works⟩ := fixed_of_cover F _ t h pos depth good (five_cover F color phase ok)
  change q.length ≤ 1 + 5 * (h - 1) at len
  exact ⟨q, by omega, works⟩

#print axioms fixed_of_cover
#print axioms five_cover
#print axioms signed_four

end GuardCover
