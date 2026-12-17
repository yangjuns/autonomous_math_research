import Model

/-!
An explicit width-five witness. The counting argument uses only the
number of clauses and the size of the support. If a fixed list qualifies,
it can miss at most two variable occurrences per clause, so the number of
distinct variables it misses is bounded by twice the number of clauses.
-/
namespace WidthFive

/-- Variable 0 is the root. The two second queries use variables 1 and 2. -/
private def second (a : Bool) : Nat := if a then 2 else 1

/-- Each pair of guard answers has a block of six private variables. -/
private def base (a b : Bool) : Nat :=
  3 + (if a then 12 else 0) + (if b then 6 else 0)

private def guarded (a b : Bool) (x : Nat) : Row :=
  [(0,!a), (second a,!b), (x,true), (x+1,true), (x+2,true)]

private def block (a b : Bool) : Formula :=
  [guarded a b (base a b), guarded a b (base a b + 3)]

private def witness : Formula :=
  block false false ++ block false true ++ block true false ++ block true true

private theorem width : WidthFiveCNF witness := by
  unfold WidthFiveCNF
  decide

/-- At most two clauses survive the guards. Query one private variable
in each of these clauses, independently of any earlier private answer. -/
private theorem adaptive : Adaptive4 witness := by
  refine ⟨0, second, base, fun a b _ => base a b + 3, ?_, ?_⟩
  · decide
  · unfold Qualifies
    decide

/-- The right-hand list need not be duplicate-free. -/
private theorem lengthBound (A B : List Nat) (distinct : A.Nodup)
    (sub : ∀ x ∈ A, x ∈ B) : A.length ≤ B.length := by
  induction A generalizing B with
  | nil => exact Nat.zero_le _
  | cons a A ih =>
    obtain ⟨absent, tail⟩ := List.nodup_cons.mp distinct
    have ha := sub a (by simp)
    have le : A.length ≤ (B.erase a).length := by
      apply ih _ tail
      intro x hx
      have ne : x ≠ a := fun e => absent (e ▸ hx)
      exact (List.mem_erase_of_ne ne).mpr (sub x (List.mem_cons.mpr (.inr hx)))
    rw [List.length_erase_of_mem ha] at le
    have := List.length_pos_of_mem ha
    rw [List.length_cons]
    omega

private def missed (F : Formula) (S : List Nat) : List Nat :=
  F.flatMap fun C => (Unset C S).map Prod.fst

private theorem missedBound (F : Formula) (S : List Nat) (ok : FixedFor F S) :
    (missed F S).length ≤ 2 * F.length := by
  induction F with
  | nil => exact Nat.le_refl _
  | cons C F ih =>
    have head := ok C (by simp)
    have tail := ih (fun D hD => ok D (List.mem_cons.mpr (.inr hD)))
    simp only [missed, List.flatMap_cons, List.length_append, List.length_map,
      List.length_cons] at tail ⊢
    omega

/-- All 27 variables occur among the eight clauses. -/
private theorem support : ∀ x ∈ List.range 27,
    x ∈ witness.flatMap (fun C => C.map Prod.fst) := by
  decide

theorem lower : ∃ F : Formula, WidthFiveCNF F ∧ Adaptive4 F ∧
    ∀ S : List Nat, FixedFor F S → 11 ≤ S.length := by
  refine ⟨witness, width, adaptive, ?_⟩
  intro S ok
  have cover : ∀ x ∈ List.range 27, x ∈ S ++ missed witness S := by
    intro x hx
    rw [List.mem_append]
    by_cases h : x ∈ S
    · exact Or.inl h
    right
    obtain ⟨C,hC,occ⟩ := List.mem_flatMap.mp (support x hx)
    obtain ⟨l,hl,eq⟩ := List.mem_map.mp occ
    refine List.mem_flatMap.mpr ⟨C,hC,List.mem_map.mpr ⟨l,?_,eq⟩⟩
    exact List.mem_filter.mpr ⟨hl, by simp [eq,h]⟩
  have count := lengthBound _ _ List.nodup_range cover
  rw [List.length_range, List.length_append] at count
  have bound := missedBound witness S ok
  have size : witness.length = 8 := by decide
  omega

#print axioms lower
end WidthFive
