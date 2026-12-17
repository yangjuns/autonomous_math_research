import Model

namespace WidthFive

/-- Restrict the assignment to the selected variables, preserving their order. -/
def signedPath (S : List Nat) (values : Nat → Bool) : Row :=
  S.map fun v => (v, values v)

/-- Under every assignment to the fixed list, every surviving clause has width at most two. -/
def Strong (F : Formula) (S : List Nat) : Prop :=
  ∀ values : Nat → Bool, ∀ C ∈ F, Qualifies C (signedPath S values)

private theorem pathVars (S : List Nat) (values : Nat → Bool) :
    (signedPath S values).map Prod.fst = S := by
  simp [signedPath, List.map_map, Function.comp_def]

/-- Choose a value that falsifies the clause's literal on each selected variable.
Distinct underlying variables in the clause make these choices consistent. -/
private theorem falsifyingPath (C : Row) (S : List Nat) (d : (C.map Prod.fst).Nodup) :
    ∃ values : Nat → Bool, ∀ l ∈ C, l ∉ signedPath S values := by
  refine ⟨fun v => decide ((v, true) ∉ C), ?_⟩
  intro l hl member
  obtain ⟨v, _, rfl⟩ := List.mem_map.mp member
  obtain ⟨b, hb⟩ := lastAnswer C d v
  by_cases h : (v, true) ∈ C
  · cases b
    · exact hb (by simpa [h] using hl)
    · exact hb h
  · simp [h] at hl

/-- The falsifying assignment may depend on the clause, since strong
restriction quantifies universally over assignments and clauses. -/
theorem strong_iff (F : Formula) (S : List Nat) (w : WidthFiveCNF F) :
    Strong F S ↔ FixedFor F S := by
  constructor
  · intro strong C hc
    obtain ⟨values, avoid⟩ := falsifyingPath C S (w C hc).2
    simpa only [pathVars] using strong values C hc avoid
  · intro fixed values C hc _
    rw [pathVars]
    exact fixed C hc

end WidthFive
