import Std

namespace Projection

abbrev Bits (n : Nat) := Fin n → Bool

def dot : (n : Nat) → Bits n → Bits n → Bool
  | 0, _, _ => false
  | n+1, x, y => (x 0 && y 0) ^^ dot n (fun i => x i.succ) (fun i => y i.succ)

variable {n : Nat} {α : Type}

def pref (a : Bool) (x : Bits n) : Bits (n+1) := Fin.cases a x

@[simp] theorem dot_pref (a b : Bool) (x y : Bits n) :
    dot (n+1) (pref a x) (pref b y) = ((a && b) ^^ dot n x y) := by
  simp [dot, pref]

def Mix (z x y : Bits n) := ∀ i, z i = x i ∨ z i = y i

theorem mix_pref {c a b : Bool} {z x y : Bits n}
    (hc : c = a ∨ c = b) (hz : Mix z x y) :
    Mix (pref c z) (pref a x) (pref b y) := by
  intro i
  cases i using Fin.cases with
  | zero => simpa [pref] using hc
  | succ j => simpa [pref] using hz j

def Box (D : Bits n → Bits n → Prop) :=
  ∀ x y x' y' u v, D x y → D x' y' → Mix u x x' → Mix v y y' → D u v

def IsCover (L : List α) (D : α → Bits n → Bits n → Prop) (p : Bool) :=
  ∀ x y, (∃ c ∈ L, D c x y) ↔ dot n x y = p

def Hit (D : α → Bits (n+1) → Bits (n+1) → Prop) (a b : Bool) (c : α) :=
  ∃ x y, D c (pref a x) (pref b y)

theorem incompatible {L : List α} {D : α → Bits (n+1) → Bits (n+1) → Prop}
    {p : Bool} (box : ∀ c, Box (D c)) (eq : IsCover L D p)
    {c : α} (hc : c ∈ L) {a b a' b' : Bool}
    (h : Hit D a b c) (h' : Hit D a' b' c)
    (u v : Bool) (hu : u = a ∨ u = a') (hv : v = b ∨ v = b')
    (opp : (a && b) ≠ (u && v)) : False := by
  obtain ⟨x,y,hxy⟩ := h
  obtain ⟨x',y',hxy'⟩ := h'
  have hz := box c _ _ _ _ _ _ hxy hxy'
      (mix_pref hu (fun _ => .inl rfl)) (mix_pref hv (fun _ => .inl rfl))
  have hd := ((eq _ _).mp ⟨c,hc,hxy⟩).trans ((eq _ _).mp ⟨c,hc,hz⟩).symm
  rw [dot_pref, dot_pref] at hd
  have cancel : ∀ i j k : Bool, (i ^^ k) = (j ^^ k) → i = j := by decide
  exact opp (cancel _ _ _ hd)

theorem three_parts (L : List α) (f g h : α → Bool)
    (disj : ∀ c ∈ L, (f c → g c → False) ∧ (f c → h c → False) ∧ (g c → h c → False)) :
    (L.filter f).length + (L.filter g).length + (L.filter h).length ≤ L.length := by
  induction L with
  | nil => simp
  | cons c L ih =>
    have prev := ih (fun x hx => disj x (List.mem_cons_of_mem _ hx))
    have d := disj c (by simp)
    simp only [List.filter_cons, List.length_cons]
    cases ef : f c <;> cases eg : g c <;> cases eh : h c <;> simp [ef, eg, eh] at d ⊢ <;> omega

def target (n : Nat) (p : Bool) := if p then 3^n - 1 else 3^n + 1

theorem lower (n : Nat) (L : List α) (D : α → Bits n → Bits n → Prop) (p : Bool)
    (box : ∀ c, Box (D c)) (eq : IsCover L D p) :
    target n p ≤ 2 * L.length := by
  classical
  induction n generalizing L p with
  | zero =>
    cases p
    · obtain ⟨c,hc,_⟩ := (eq (fun _ => false) (fun _ => false)).mpr rfl
      have := List.length_pos_of_mem hc
      simp [target]
      omega
    · simp [target]
  | succ n ih =>
    let hit := fun a b c => decide (Hit D a b c)
    have step (a b : Bool) :
        target n ((a && b) ^^ p) ≤ 2 * (L.filter (hit a b)).length := by
      apply ih _ (fun c x y => D c (pref a x) (pref b y))
      · intro c x y x' y' u v h k hu hv
        exact box c _ _ _ _ _ _ h k (mix_pref (.inl rfl) hu) (mix_pref (.inl rfl) hv)
      · intro x y
        have h := eq (pref a x) (pref b y)
        rw [dot_pref] at h
        have e : ((a && b) ^^ dot n x y) = p ↔ dot n x y = ((a && b) ^^ p) := by
          cases a <;> cases b <;> cases p <;> cases dot n x y <;> decide
        rw [← e, ← h]
        constructor
        · rintro ⟨c,hc,hxy⟩
          exact ⟨c,(List.mem_filter.mp hc).1,hxy⟩
        · rintro ⟨c,hc,hxy⟩
          exact ⟨c,List.mem_filter.mpr ⟨hc,decide_eq_true (show Hit D a b c from ⟨x,y,hxy⟩)⟩,hxy⟩
    have total := three_parts L (hit false true) (hit true false) (hit true true) (by
      intro c hc
      simp only [hit, decide_eq_true_eq]
      exact ⟨fun h k => incompatible box eq hc h k true true (.inr rfl) (.inl rfl) (by decide),
             fun h k => incompatible box eq hc h k true true (.inr rfl) (.inl rfl) (by decide),
             fun h k => incompatible box eq hc h k true true (.inl rfl) (.inr rfl) (by decide)⟩)
    have ha := step false true
    have hb := step true false
    have hc := step true true
    have hp : 0 < 3^n := Nat.pow_pos (by decide)
    cases p <;> simp [target,Nat.pow_succ] at ha hb hc ⊢ <;> omega

/-- Side, coordinate, and the bit that falsifies the literal.
    False selects the first vector and true selects the second. -/
abbrev Lit (n : Nat) := Bool × Fin n × Bool
abbrev Clause (n : Nat) := List (Lit n)

def Reject (C : Clause n) (x y : Bits n) : Prop :=
  ∀ l ∈ C, (if l.1 then y l.2.1 else x l.2.1) = l.2.2

theorem box_reject (C : Clause n) : Box (Reject C) := by
  intro x y x' y' u v h h' hu hv l hl
  have e := h l hl
  have e' := h' l hl
  cases he : l.1 <;> simp [he] at e e' ⊢
  · exact (hu _).elim (fun k => k.trans e) (fun k => k.trans e')
  · exact (hv _).elim (fun k => k.trans e) (fun k => k.trans e')

def Affine (A : Bits n → Bits n → Prop) :=
  ∀ x y u v r s, A x y → A u v → A r s →
    A (fun i => x i ^^ u i ^^ r i) (fun i => y i ^^ v i ^^ s i)

def Exact (L : List (Clause n)) (A : Bits n → Bits n → Prop) :=
  ∀ x y, dot n x y = false ↔ A x y ∧ ∀ c ∈ L, ¬ Reject c x y

theorem axes (n : Nat) (x : Bits n) :
    dot n x (fun _ => false) = false ∧ dot n (fun _ => false) x = false := by
  induction n with
  | zero => simp [dot]
  | succ n ih => simp [dot, (ih (fun i => x i.succ)).1, (ih (fun i => x i.succ)).2]

theorem sharp_lower (L : List (Clause n)) (A : Bits n → Bits n → Prop)
    (aff : Affine A) (eq : Exact L A) :
    (∀ x y, A x y) ∧ 3^n - 1 ≤ 2 * L.length := by
  have all : ∀ x y, A x y := by
    intro x y
    let z : Bits n := fun _ => false
    have ax : ∀ w, A w z := fun w => ((eq w z).mp (axes n w).1).1
    have ay : A z y := ((eq z y).mp (axes n y).2).1
    simpa [z] using aff x z z y z z (ax x) ay (ax z)
  refine ⟨all, lower n L Reject true box_reject ?_⟩
  intro x y
  have hx := eq x y
  simp only [all, true_and] at hx
  constructor
  · rintro ⟨c,hc,h⟩
    cases hf : dot n x y with
    | false => exact False.elim (hx.mp hf c hc h)
    | true => rfl
  · intro ht
    apply Classical.byContradiction
    intro no
    have hf := hx.mpr (fun c hc h => no ⟨c,hc,h⟩)
    exact Bool.false_ne_true (hf.symm.trans ht)

def lift (head : Clause (n+1)) (C : Clause n) : Clause (n+1) :=
  head ++ C.map (fun l => (l.1,l.2.1.succ,l.2.2))

def build : (n : Nat) → Bool → List (Clause n)
  | 0, false => [[]]
  | 0, true => []
  | n+1, p =>
    (build n p).map (lift [(false,0,false)]) ++
    (build n p).map (lift [(true,0,false)]) ++
    (build n (!p)).map (lift [(false,0,true),(true,0,true)])

theorem size (n : Nat) (p : Bool) : 2 * (build n p).length = target n p := by
  induction n generalizing p with
  | zero => cases p <;> rfl
  | succ n ih =>
    have a := ih false
    have b := ih true
    have pos : 0 < 3^n := Nat.pow_pos (by decide)
    cases p <;> simp [build,target,Nat.pow_succ] at a b ⊢ <;> omega

theorem lift_rule (L : List (Clause n)) (head : Clause (n+1)) (x y : Bits (n+1)) :
    (∃ c ∈ L.map (lift head), Reject c x y) ↔
    Reject head x y ∧ ∃ c ∈ L, Reject c (fun i => x i.succ) (fun i => y i.succ) := by
  constructor
  · rintro ⟨c,hc,hr⟩
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hc
    refine ⟨fun l hl => hr l (List.mem_append.mpr (.inl hl)), t, ht, ?_⟩
    intro l hl
    exact hr (l.1,l.2.1.succ,l.2.2)
      (List.mem_append.mpr (.inr (List.mem_map.mpr ⟨l,hl,rfl⟩)))
  · rintro ⟨hh,c,hc,h⟩
    refine ⟨lift head c,List.mem_map.mpr ⟨c,hc,rfl⟩,?_⟩
    intro l hl
    rcases List.mem_append.mp hl with a | b
    · exact hh l a
    · obtain ⟨t,ht,rfl⟩ := List.mem_map.mp b
      exact h t ht

theorem complete (n : Nat) (p : Bool) : IsCover (build n p) Reject p := by
  induction n generalizing p with
  | zero => cases p <;> simp [IsCover,build,dot,Reject]
  | succ n ih =>
    intro x y
    rw [build,dot]
    simp only [List.mem_append, or_and_right, exists_or, lift_rule, ih p _ _, ih (!p) _ _]
    simp [Reject]
    cases x 0 <;> cases y 0 <;> cases p <;> cases dot n (fun i => x i.succ) (fun i => y i.succ) <;> decide

theorem sharp_upper (n : Nat) :
    ∃ L : List (Clause n), Exact L (fun _ _ => True) ∧ 2 * L.length = 3^n - 1 := by
  refine ⟨build n true, ?_, size n true⟩
  intro x y
  simp only [true_and]
  constructor
  · intro hf c hc hr
    exact Bool.false_ne_true (hf.symm.trans ((complete n true x y).mp ⟨c,hc,hr⟩))
  · intro h
    apply Bool.eq_false_iff.mpr
    intro ht
    obtain ⟨c,hc,hc'⟩ := (complete n true x y).mpr ht
    exact h c hc hc'

#print axioms sharp_lower
#print axioms sharp_upper
end Projection
