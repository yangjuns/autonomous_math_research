import Sets
import Lower
import Trees

namespace WidthFive

/-- Collect the internal labels below a path. If the path avoids a
clause, the collected labels together with the path meet its demand. -/
private theorem collect (F : Formula) (w : WidthFiveCNF F) (t : Nat)
    (p : Row) (tree : Can F t p) :
    ∃ S : List Nat, S.length + 1 ≤ 2^t ∧
      ∀ C ∈ F, (∀ l ∈ C, l ∉ p) → (Unset C (S ++ p.map Prod.fst)).length ≤ 2 := by
  have stop (p : Row) (n : Nat) (ok : ∀ C ∈ F, Qualifies C p) :
      ∃ S : List Nat, S.length + 1 ≤ 2^n ∧
        ∀ C ∈ F, (∀ l ∈ C, l ∉ p) → (Unset C (S ++ p.map Prod.fst)).length ≤ 2 :=
    ⟨[], Nat.pow_pos (by decide), ok⟩
  induction t generalizing p with
  | zero => exact stop p _ tree
  | succ t ih =>
    rw [Can] at tree
    rcases tree with ok | ⟨v, _, next⟩
    · exact stop p _ ok
    obtain ⟨A,ha,ca⟩ := ih _ (next false)
    obtain ⟨B,hb,cb⟩ := ih _ (next true)
    refine ⟨v :: (A ++ B), ?_, ?_⟩
    · rw [Nat.pow_succ, List.length_cons, List.length_append]
      omega
    intro C hc avoids
    obtain ⟨b,h⟩ := lastAnswer C (w C hc).2 v
    have ext : ∀ l ∈ C, l ∉ (v,b) :: p := by
      intro l hl here
      rcases List.mem_cons.mp here with rfl | he
      · exact h hl
      · exact avoids l hl he
    cases b
    · refine Nat.le_trans (unsetMono _ _ _ ?_) (ca C hc ext)
      intro x hx; simp at hx ⊢; rcases hx with h | h | h <;> simp [h]
    · refine Nat.le_trans (unsetMono _ _ _ ?_) (cb C hc ext)
      intro x hx; simp at hx ⊢; rcases hx with h | h | h <;> simp [h]

/-- Main theorem. The paper includes this statement directly from this file. -/
theorem sharp :
    (∀ F : Formula, WidthFiveCNF F → Can F 4 [] →
      ∃ S : List Nat, Backdoor F S ∧ S.length ≤ 11) ∧
    (∃ F : Formula, WidthFiveCNF F ∧ Can F 4 [] ∧ ¬Can F 3 [] ∧
      (∃ S : List Nat, Backdoor F S ∧ S.length = 11) ∧
      ∀ S : List Nat, Backdoor F S → 11 ≤ S.length) := by
  constructor
  · intro F w h
    exact upperSet F w ((can_iff F).mp h)
  obtain ⟨F,w,h,lb⟩ := lower
  have min (S : List Nat) (bd : Backdoor F S) : 11 ≤ S.length :=
    lb S ((strong_iff F S w).mp bd.2.2)
  obtain ⟨S,bd,le⟩ := upperSet F w h
  refine ⟨F,w,(can_iff F).mpr h,?_,⟨S,bd,Nat.le_antisymm le (min S bd)⟩,min⟩
  intro short
  obtain ⟨A,size,ok⟩ := collect F w 3 [] short
  have fixed : FixedFor F A := by
    intro C hc
    simpa using ok C hc (by simp)
  have := lb A fixed
  omega

#print axioms sharp
end WidthFive
