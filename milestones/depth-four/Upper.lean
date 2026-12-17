import Model

/-!
At depth four take every prefix of length two. For a pair of signed
literals on distinct variables, each query has an answer avoiding both.
The root and its two children account for at most three variables.
-/

namespace WidthFive

theorem upper (F : Formula) (w : WidthFiveCNF F) (h : Adaptive4 F) :
    ∃ S : List Nat, S.length ≤ 11 ∧ FixedFor F S := by
  obtain ⟨r, y, q, f, distinct, good⟩ := h
  let rows := [(false,false), (false,true), (true,false), (true,true)]
  let P (i : Bool × Bool) : Row := [(y i.1,i.2), (r,i.1)]
  let old := [r, y false, y true]
  have allRows (i : Bool × Bool) : i ∈ rows := by
    obtain ⟨a,b⟩ := i
    cases a <;> cases b <;> simp [rows]
  have cover (i : Bool × Bool) : ∀ x ∈ P i, x.1 ∈ old := by
    obtain ⟨a,b⟩ := i
    cases a <;> simp [P, old]
  have rich (i : Bool × Bool) (v : Nat) : ∃ x ∈ P i, x.1 ≠ v := by
    by_cases hv : r = v
    · have hy : y i.1 ≠ r := by
        have d := distinct i.1 i.2 false
        simp only [List.nodup_cons, List.mem_cons, List.not_mem_nil, or_false] at d
        exact d.2.2.1
      exact ⟨(y i.1,i.2), by simp [P], hv ▸ hy⟩
    · exact ⟨(r,i.1), by simp [P], hv⟩
  have avoid : Avoids P := by
    intro x z hne
    have d : ([x,z].map Prod.fst).Nodup := by simp [hne]
    obtain ⟨a,ha⟩ := lastAnswer [x,z] d r
    obtain ⟨b,hb⟩ := lastAnswer [x,z] d (y a)
    refine ⟨(a,b), ?_⟩
    simpa [P, eq_comm, and_assoc, and_left_comm, and_comm] using And.intro ha hb
  obtain ⟨S, size, works⟩ := reduction rows allRows cover rich avoid
    (fun i => q i.1 i.2) (fun i => f i.1 i.2)
  refine ⟨S, size, ?_⟩
  intro C mem
  obtain ⟨width, nd⟩ := w C mem
  exact works C width nd fun i c d => good i.1 i.2 c d C mem

#print axioms upper
end WidthFive
