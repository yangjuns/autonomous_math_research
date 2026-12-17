/- The first-crossing argument in §4 of docs/LINEAR_RESOLUTION.md.
   Only the numerical induction is formalized here. -/
namespace ResolutionThreshold

/-- An increasing rank orders the nodes of a derivation. A node above the
    threshold must be accounted for by two earlier nodes, with repetition
    allowed for a unary inference. A forbidden interval then rules out every
    crossing, including jumps above its upper endpoint. -/
theorem noCrossing {Node : Type u} (rank weight : Node → Nat) (B : Nat)
    (parents : ∀ x, B < weight x → ∃ y z,
      rank y < rank x ∧ rank z < rank x ∧ weight x ≤ weight y + weight z)
    (gap : ∀ x, B < weight x → weight x ≤ B + B → False) :
    ∀ x, weight x ≤ B := by
  have bound : ∀ n : Nat, ∀ x, rank x = n → weight x ≤ B := by
    intro n
    induction n using Nat.strongRecOn with
    | ind n ih =>
      intro x hx
      apply Nat.le_of_not_gt
      intro h
      obtain ⟨y, z, hy, hz, hw⟩ := parents x h
      rw [hx] at hy hz
      exact gap x h (Nat.le_trans hw (Nat.add_le_add
        (ih (rank y) hy y rfl) (ih (rank z) hz z rfl)))
  exact fun x => bound (rank x) x rfl

/-- Here boundary counts variables private to the chosen support. Expansion
    and containment in the line's variables plus at most three assigned
    variables are hypotheses. The nodes may also be successive support unions,
    with their individual summands included as earlier nodes. -/
theorem supportBound {Node : Type u} (rank weight boundary : Node → Nat)
    (w L : Nat) (room : 4 * (w + 3) ≤ L)
    (parents : ∀ x, 2 * (w + 3) < weight x → ∃ y z,
      rank y < rank x ∧ rank z < rank x ∧ weight x ≤ weight y + weight z)
    (expansion : ∀ x, 0 < weight x → weight x ≤ L → weight x < 2 * boundary x)
    (containment : ∀ x, boundary x ≤ w + 3) :
    ∀ x, weight x ≤ 2 * (w + 3) := by
  apply noCrossing rank weight _ parents
  intro x above below
  have double : 2 * (w + 3) + 2 * (w + 3) = 4 * (w + 3) := by
    rw [Nat.mul_comm 2 (w + 3), Nat.mul_comm 4 (w + 3)]
    exact (Nat.mul_add (w + 3) 2 2).symm
  have h := expansion x (Nat.lt_of_le_of_lt (Nat.zero_le _) above)
    (Nat.le_trans below (Nat.le_trans (Nat.le_of_eq double) room))
  exact Nat.not_lt_of_ge (Nat.mul_le_mul_left 2 (containment x))
    (Nat.lt_trans above h)

end ResolutionThreshold

#print axioms ResolutionThreshold.noCrossing
#print axioms ResolutionThreshold.supportBound
