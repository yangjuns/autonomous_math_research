import Main

/-!
A second description of the specification, expanded at the interface.
The recursive tree definition uses fresh queries and both answer branches.
Fixed variables are quantified before their assignment. No auxiliary
condition such as pair avoidance is supplied by the caller.
-/
namespace WidthFive

/-- Check that the exported theorem has the intended type even after
unfolding the fixed-set and width predicates. -/
example :
    let valid := fun F : List (List (Nat × Bool)) =>
      ∀ C ∈ F, C.length ≤ 5 ∧ (C.map Prod.fst).Nodup
    let fixed := fun (F : Formula) (S : List Nat) =>
      S.Nodup ∧ (∀ v ∈ S, v ∈ F.flatMap (fun C => C.map Prod.fst)) ∧
      ∀ values : Nat → Bool, ∀ C ∈ F,
        (∀ l ∈ C, l ∉ S.map (fun x => (x, values x))) →
        (C.filter (fun l => !(S.map (fun x => (x, values x)) |>.map Prod.fst).contains l.1)).length ≤ 2
    (∀ F, valid F → Can F 4 [] → ∃ S, fixed F S ∧ S.length ≤ 11) ∧
    (∃ F, valid F ∧ Can F 4 [] ∧ ¬Can F 3 [] ∧
      (∃ S, fixed F S ∧ S.length = 11) ∧
      ∀ S, fixed F S → 11 ≤ S.length) := sharp

-- A qualifying empty clause cannot mask a remaining triple.
example : ¬ Can [[], [(0,true),(1,true),(2,true)]] 0 [] := by
  unfold Can Qualifies
  decide

-- Tautological clauses and duplicate variables are outside this model.
example : ¬ WidthFiveCNF [[(0,true),(0,false)]] := by
  unfold WidthFiveCNF
  decide

-- The fixed set cannot contain labels absent from the formula.
example : ¬ Backdoor [] [100] := by
  intro h
  simpa [support] using h.2.1 100 (by simp)

#print axioms sharp
end WidthFive
