import Model

/-!
Binary adaptive query trees with early stopping. The current path lists
the literals made true so far, most recent first. A query can name any
natural number absent from the path. This permits fresh dummy labels.
-/
namespace WidthFive

/-- A tree using at most the remaining budget can qualify all clauses. -/
def Can (F : Formula) (budget : Nat) (path : Row) : Prop :=
  match budget with
  | 0 => ∀ C ∈ F, Qualifies C path
  | n + 1 =>
    (∀ C ∈ F, Qualifies C path) ∨
    ∃ v : Nat, v ∉ path.map Prod.fst ∧ ∀ a : Bool, Can F n ((v,a) :: path)

private theorem sumBound (xs : List Nat) : ∀ v ∈ xs, v ≤ xs.sum := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    intro v hv
    rw [List.sum_cons]
    rcases List.mem_cons.mp hv with rfl | h
    · omega
    · have := ih v h
      omega

/-- Extending a path cannot turn a qualifying clause into a failure. -/
private theorem keepQualifying {C path : Row} (h : Qualifies C path) (l : Lit) :
    Qualifies C (l :: path) := by
  intro none
  have bound := h (fun x hx hx' => none x hx (List.mem_cons.mpr (Or.inr hx')))
  apply Nat.le_trans _ bound
  apply unsetMono
  intro v hv
  exact List.mem_cons.mpr (Or.inr hv)

/-- Even when the tree could stop, it can spend one more query. -/
private theorem expand {F : Formula} {n : Nat} {path : Row}
    (h : Can F (n + 1) path) :
    ∃ v : Nat, v ∉ path.map Prod.fst ∧ ∀ a : Bool, Can F n ((v,a) :: path) := by
  rw [Can] at h
  rcases h with stop | query
  · let v := (path.map Prod.fst).sum + 1
    have fresh : v ∉ path.map Prod.fst := by
      intro mem
      have bound := sumBound _ v mem
      exact Nat.not_succ_le_self _ bound
    refine ⟨v, fresh, fun a => ?_⟩
    have done (C) (mem : C ∈ F) := keepQualifying (stop C mem) (v,a)
    cases n with
    | zero => exact done
    | succ n => exact Or.inl done
  · exact query

/-- A depth budget of four and the full four-layer description coincide. -/
theorem can_iff (F : Formula) : Can F 4 [] ↔ Adaptive4 F := by
  constructor
  · intro h
    obtain ⟨r, _, hr⟩ := expand h
    obtain ⟨y, hy⟩ := Classical.axiomOfChoice fun a => expand (hr a)
    obtain ⟨q, hq⟩ := Classical.axiomOfChoice fun a =>
      Classical.axiomOfChoice fun b => expand ((hy a).2 b)
    obtain ⟨f, hf⟩ := Classical.axiomOfChoice fun a =>
      Classical.axiomOfChoice fun b =>
        Classical.axiomOfChoice fun c => expand ((hq a b).2 c)
    refine ⟨r, y, q, f, ?_, ?_⟩
    · intro a b c
      exact List.nodup_cons.mpr ⟨(hf a b c).1,
        List.nodup_cons.mpr ⟨(hq a b).1,
          List.nodup_cons.mpr ⟨(hy a).1, by simp⟩⟩⟩
    · intro a b c d
      exact (hf a b c).2 d
  · rintro ⟨r,y,q,f,nd,good⟩
    refine Or.inr ⟨r, by simp, fun a => ?_⟩
    have n₂ := (List.nodup_cons.mp (List.nodup_cons.mp (nd a false false)).2).2
    refine Or.inr ⟨y a, (List.nodup_cons.mp n₂).1, fun b => ?_⟩
    have n₃ := (List.nodup_cons.mp (nd a b false)).2
    refine Or.inr ⟨q a b, (List.nodup_cons.mp n₃).1, fun c => ?_⟩
    exact Or.inr ⟨f a b c, (List.nodup_cons.mp (nd a b c)).1, good a b c⟩

#print axioms can_iff
end WidthFive
