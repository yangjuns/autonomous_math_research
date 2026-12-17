import Std

/-!
The two-query reduction for width five.  A literal (v,b) is true when
variable v receives b. A path lists the literals made true.  The application
in Upper.lean supplies the prefixes and verifies their hypotheses.
A family indexed by I is listed in rows. Its old labels are listed in
old. Richness says that every row has at least two distinct labels.
The next label is q i and the last label is f i b after answer b.
The conclusion bounds the number of unassigned literals in each clause
for a fixed list S. Satisfaction can only delete additional clauses.
Trees.lean handles early stopping. Lower.lean proves the matching bound.
-/
namespace WidthFive

abbrev Lit := Nat × Bool
abbrev Row := List Lit

def Avoids {I : Type} (P : I → Row) : Prop :=
  ∀ x y : Lit, x.1 ≠ y.1 → ∃ i, x ∉ P i ∧ y ∉ P i

/-- A restriction leaves at most two literals in an unsatisfied clause. -/
def Unset (C : Row) (S : List Nat) := C.filter fun l => !(S.contains l.1)

def Qualifies (C path : Row) : Prop :=
  (∀ l ∈ C, l ∉ path) → (Unset C (path.map Prod.fst)).length ≤ 2

variable {I : Type} {P : I → Row} {old : List Nat} {q : I → Nat}
  {single : I → Bool}

/-- A single row retains answer false. All other rows split. -/
def Allowed (single : I → Bool) (i : I) (b : Bool) : Prop :=
  b = false ∨ single i = false

structure Selection (P : I → Row) (old : List Nat) (q : I → Nat)
    (single : I → Bool) : Prop where
  covers : ∀ i, ∀ x ∈ P i, x.1 ∈ old
  rich : ∀ i v, ∃ x ∈ P i, x.1 ≠ v
  avoids : Avoids P
  fresh : ∀ i, single i = true → q i ∉ old
  representative : ∀ i, q i ∉ old → ∃ j, single j = true ∧ q j = q i
  unique : ∀ i j, single i = true → single j = true → q i = q j → i = j

/-- Replace a new literal by an old literal on its representative row.
Avoiding the replacement prevents a compulsory answer from hitting x.
The chosen replacement can avoid any given variable v distinct from x. -/
theorem proxy (s : Selection P old q single) (x : Lit) (v : Nat) (hx : x.1 ≠ v) :
    ∃ z : Lit, z.1 ≠ v ∧ ∀ i, z ∉ P i →
      x ∉ P i ∧ (single i = true → q i ≠ x.1) := by
  by_cases h : x.1 ∈ old
  · refine ⟨x, hx, fun i hi => ⟨hi, ?_⟩⟩
    intro si eq
    exact s.fresh i si (eq.symm ▸ h)
  · have absent (i : I) : x ∉ P i := fun e => h (s.covers i x e)
    by_cases e : ∃ j, single j = true ∧ q j = x.1
    · obtain ⟨j, sj, qj⟩ := e
      obtain ⟨z, hz, zv⟩ := s.rich j v
      refine ⟨z, zv, fun i hi => ⟨absent i, ?_⟩⟩
      intro si qi
      have ij := s.unique i j si sj (qi.trans qj.symm)
      exact hi (ij.symm ▸ hz)
    · exact ⟨x, hx, fun i _ => ⟨absent i, fun si qi => e ⟨i, si, qi⟩⟩⟩

theorem extend (s : Selection P old q single) (x y : Lit) (h : x.1 ≠ y.1) :
    ∃ i b, Allowed single i b ∧
      x ∉ (q i,b) :: P i ∧ y ∉ (q i,b) :: P i := by
  obtain ⟨u, hu, xu⟩ := proxy s x y.1 h
  obtain ⟨v, hv, yv⟩ := proxy s y u.1 (Ne.symm hu)
  obtain ⟨i, ui, vi⟩ := s.avoids u v (Ne.symm hv)
  obtain ⟨xi, sx⟩ := xu i ui
  obtain ⟨yi, sy⟩ := yv i vi
  suffices ∃ b, Allowed single i b ∧ x ≠ (q i,b) ∧ y ≠ (q i,b) by
    obtain ⟨b, a, xb, yb⟩ := this
    exact ⟨i, b, a, by simp [xi, xb], by simp [yi, yb]⟩
  by_cases hi : single i = true
  · exact ⟨false, Or.inl rfl,
      fun e => sx hi (congrArg Prod.fst e.symm),
      fun e => sy hi (congrArg Prod.fst e.symm)⟩
  · have split (b) : Allowed single i b := Or.inr (by simp_all)
    by_cases e : x.1 = q i
    · refine ⟨!x.2, split _, ?_, fun f => h (e.trans (congrArg Prod.fst f.symm))⟩
      intro f
      have : x.2 = !x.2 := congrArg Prod.snd f
      cases hx : x.2 <;> simp [hx] at this
    · refine ⟨!y.2, split _, fun f => e (congrArg Prod.fst f), ?_⟩
      intro f
      have : y.2 = !y.2 := congrArg Prod.snd f
      cases hy : y.2 <;> simp [hy] at this

theorem avoidShort (s : Selection P old q single) (C : Row)
    (d : (C.map Prod.fst).Nodup) (n : C.length ≤ 2) :
    ∃ i b, Allowed single i b ∧ ∀ l ∈ C, l ∉ (q i,b) :: P i := by
  match C with
  | [] =>
    obtain ⟨i,b,a,_⟩ := extend s (0,false) (1,false) (by decide)
    exact ⟨i,b,a,by simp⟩
  | [x] =>
    obtain ⟨i,b,a,h,_⟩ := extend s x (x.1+1,false) (by simp)
    exact ⟨i,b,a,by simpa using h⟩
  | x :: y :: rest =>
    have : rest = [] := by simpa using n
    subst rest
    obtain ⟨i,b,a,hx,hy⟩ := extend s x y (by simpa using d)
    exact ⟨i,b,a,by simpa using And.intro hx hy⟩

def Hit (C : Row) (S : List Nat) := C.filter fun l => S.contains l.1

theorem partition (C : Row) (S : List Nat) :
    (Hit C S).length + (Unset C S).length = C.length := by
  induction C with
  | nil => rfl
  | cons l C ih =>
    unfold Hit Unset at *
    by_cases e : l.1 ∈ S <;> simp [List.filter_cons, e] at ih ⊢ <;> omega

theorem unsetMono (C : Row) (S T : List Nat) (sub : ∀ v ∈ T, v ∈ S) :
    (Unset C S).length ≤ (Unset C T).length := by
  induction C with
  | nil => exact Nat.le_refl _
  | cons l C ih =>
    unfold Unset at *
    by_cases h : l.1 ∈ T
    · simpa [List.filter_cons, h, sub _ h] using ih
    · by_cases e : l.1 ∈ S
      · simp [List.filter_cons, h, e] at ih ⊢
        omega
      · simpa [List.filter_cons, h, e] using ih

theorem lastAnswer (C : Row) (d : (C.map Prod.fst).Nodup) (v : Nat) :
    ∃ b : Bool, (v,b) ∉ C := by
  induction C with
  | nil => exact ⟨false, by simp⟩
  | cons l C ih =>
    rw [List.map_cons, List.nodup_cons] at d
    by_cases h : v = l.1
    · refine ⟨!l.2, ?_⟩
      intro e
      rcases List.mem_cons.mp e with eq | mem
      · have : (!l.2) = l.2 := congrArg Prod.snd eq
        cases hb : l.2 <;> simp [hb] at this
      · exact d.1 (List.mem_map.mpr ⟨_, mem, h⟩)
    · obtain ⟨b,hb⟩ := ih d.2
      refine ⟨b, fun e => ?_⟩
      rcases List.mem_cons.mp e with eq | mem
      · exact h (congrArg Prod.fst eq)
      · exact hb mem

/-- Charge exactly two list slots per prefix row, allowing duplicates. -/
def Fixed (old : List Nat) (rows : List I) (q : I → Nat)
    (single : I → Bool) (f : I → Bool → Nat) :=
  old ++ rows.map (fun i => f i false) ++
    rows.map (fun i => if single i then q i else f i true)

theorem coversPath (s : Selection P old q single) (rows : List I)
    (all : ∀ i, i ∈ rows) (f : I → Bool → Nat) (i : I) (b t : Bool)
    (a : Allowed single i b) :
    ∀ v ∈ (((f i b,t) :: (q i,b) :: P i).map Prod.fst),
      v ∈ Fixed old rows q single f := by
  intro v hv
  unfold Fixed
  simp only [List.map_cons, List.mem_cons, List.mem_append] at *
  rcases hv with rfl | rfl | hv
  · rcases a with rfl | hi
    · exact Or.inl (Or.inr (List.mem_map.mpr ⟨i, all i, rfl⟩))
    · cases b
      · exact Or.inl (Or.inr (List.mem_map.mpr ⟨i, all i, rfl⟩))
      · exact Or.inr (List.mem_map.mpr ⟨i, all i, by simp [hi]⟩)
  · by_cases h : q i ∈ old
    · exact Or.inl (Or.inl h)
    · obtain ⟨j, hj, eq⟩ := s.representative i h
      exact Or.inr (List.mem_map.mpr ⟨j, all j, by simp [hj,eq]⟩)
  · obtain ⟨l,hl,rfl⟩ := List.mem_map.mp hv
    exact Or.inl (Or.inl (s.covers i l hl))

/-- A single list of at most m+2k variables works for all qualifying
clauses at once. Discarding duplicate or dummy variables is optional. -/
theorem twoQueries (s : Selection P old q single) (rows : List I)
    (all : ∀ i, i ∈ rows) (f : I → Bool → Nat) :
    ∃ S : List Nat, S.length ≤ old.length + 2 * rows.length ∧
      ∀ C : Row, C.length ≤ 5 → (C.map Prod.fst).Nodup →
        (∀ i b t, Qualifies C ((f i b,t) :: (q i,b) :: P i)) →
          (Unset C S).length ≤ 2 := by
  let S := Fixed old rows q single f
  refine ⟨S, by simp [S, Fixed]; omega, ?_⟩
  intro C width d good
  apply Classical.byContradiction
  intro wide
  have hit : (Hit C S).length ≤ 2 := by
    have := partition C S
    omega
  have sub : (Hit C S).Sublist C := List.filter_sublist
  have nd := d.sublist (sub.map Prod.fst)
  obtain ⟨i,b,a,avoid⟩ := avoidShort s _ nd hit
  obtain ⟨t,ht⟩ := lastAnswer C d (f i b)
  have inside := coversPath s rows all f i b t a
  apply wide
  refine Nat.le_trans (unsetMono C S _ inside) (good i b t ?_)
  intro l hl mem
  have varmem := inside l.1 (List.mem_map.mpr ⟨l,mem,rfl⟩)
  rcases List.mem_cons.mp mem with eq | earlier
  · exact ht (eq ▸ hl)
  · exact avoid l (List.mem_filter.mpr ⟨hl,List.contains_iff_mem.mpr varmem⟩) earlier

/-- The representative of each new label may be chosen independently.
There is no need to inspect the labels of the last queries to do this. -/
theorem reduction (rows : List I) (all : ∀ i, i ∈ rows)
    (cover : ∀ i, ∀ x ∈ P i, x.1 ∈ old)
    (rich : ∀ i v, ∃ x ∈ P i, x.1 ≠ v)
    (avoid : Avoids P) (q : I → Nat) (f : I → Bool → Nat) :
    ∃ S : List Nat, S.length ≤ old.length + 2 * rows.length ∧
      ∀ C : Row, C.length ≤ 5 → (C.map Prod.fst).Nodup →
        (∀ i b t, Qualifies C ((f i b,t) :: (q i,b) :: P i)) →
          (Unset C S).length ≤ 2 := by
  classical
  obtain ⟨i₀, _⟩ := avoid (0,false) (1,false) (by decide)
  let rep (v : Nat) := if h : ∃ i, q i = v then Classical.choose h else i₀
  have ok (i : I) : q (rep (q i)) = q i := by
    have h : ∃ j, q j = q i := ⟨i, rfl⟩
    simp only [rep, dif_pos h]
    exact Classical.choose_spec h
  let keep (i : I) := decide (q i ∉ old ∧ rep (q i) = i)
  have spec (i : I) : keep i = true ↔ q i ∉ old ∧ rep (q i) = i := by
    simp [keep]
  have s : Selection P old q keep := by
    refine ⟨cover, rich, avoid, fun i h => ((spec i).mp h).1, ?_, ?_⟩
    · intro i hi
      refine ⟨rep (q i), (spec _).mpr ?_, ok i⟩
      rw [ok i]
      exact ⟨hi, rfl⟩
    · intro i j a b h
      exact ((spec i).mp a).2.symm.trans
        ((congrArg rep h).trans ((spec j).mp b).2)
  exact twoQueries s rows all f

#print axioms reduction
end WidthFive
