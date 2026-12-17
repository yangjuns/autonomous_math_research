import Semantics
import Upper

namespace WidthFive

def support (F : Formula) : List Nat := F.flatMap (fun C => C.map Prod.fst)

/-- A finite set is represented by a duplicate-free list of occurring variables. -/
def Backdoor (F : Formula) (S : List Nat) : Prop :=
  S.Nodup ∧ (∀ v ∈ S, v ∈ support F) ∧ Strong F S

private theorem trim (F : Formula) (S : List Nat) :
    ∃ T : List Nat, T.Nodup ∧ (∀ v ∈ T, v ∈ support F) ∧ T.length ≤ S.length ∧
      ∀ v ∈ support F, v ∈ S → v ∈ T := by
  induction S with
  | nil => exact ⟨[], by simp⟩
  | cons x xs ih =>
    obtain ⟨T, nodup, inside, len, keep⟩ := ih
    by_cases add : x ∈ support F ∧ x ∉ T
    · refine ⟨x :: T, List.nodup_cons.mpr ⟨add.2,nodup⟩, ?_, by simpa using len, ?_⟩
      · intro v hv
        rcases List.mem_cons.mp hv with rfl | h
        · exact add.1
        · exact inside v h
      · intro v hv hs
        exact List.mem_cons.mpr ((List.mem_cons.mp hs).imp_right (keep v hv))
    · refine ⟨T, nodup, inside, by simp only [List.length_cons]; omega, ?_⟩
      intro v hv hs
      rcases List.mem_cons.mp hs with rfl | h
      · exact Classical.byContradiction fun h => add ⟨hv,h⟩
      · exact keep v hv h

/-- Trim repeated and unused labels, preserving every clause demand. -/
theorem upperSet (F : Formula) (w : WidthFiveCNF F) (h : Adaptive4 F) :
    ∃ S : List Nat, Backdoor F S ∧ S.length ≤ 11 := by
  obtain ⟨S,size,ok⟩ := upper F w h
  obtain ⟨T,nd,sub,len,keep⟩ := trim F S
  refine ⟨T, ⟨nd,sub,(strong_iff F T w).mpr ?_⟩, Nat.le_trans len size⟩
  intro C hc
  have smaller : (Unset C T).Sublist (Unset C S) := by
    suffices ∀ L : Row, (∀ l ∈ L, l ∈ C) → (Unset L T).Sublist (Unset L S) from
      this C (fun _ h => h)
    intro L
    induction L with
    | nil => intro; exact List.Sublist.slnil
    | cons x xs ih =>
      intro h
      have tail := ih (fun l m => h l (List.mem_cons.mpr (.inr m)))
      have present : x.1 ∈ support F :=
        List.mem_flatMap.mpr ⟨C,hc,List.mem_map.mpr ⟨x,h x (by simp),rfl⟩⟩
      by_cases hS : x.1 ∈ S
      · simpa [Unset,hS,keep _ present hS] using tail
      · by_cases hT : x.1 ∈ T
        · simpa [Unset,hS,hT] using tail.cons x
        · simpa [Unset,hS,hT] using tail.cons₂ x
  exact Nat.le_trans smaller.length_le (ok C hc)

end WidthFive
