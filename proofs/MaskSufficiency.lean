
namespace Masked
open Preview

/- Wait until the uniform coverage threshold b. Request r is released
   at time r, so a service of visit r = (i,k) always hits row i at or
   beyond k. Only the current column and its outgoing edges are inspected. -/
private def visible (E : Table) (b : Nat) (C X : Table) (n r : Nat) : Prop :=
  b ≤ n ∧ r ≤ n ∧ (∀ t, t < n → ¬ X t r) ∧
    ∃ m, (m = n ∨ E n m) ∧ C (row r) m

private def step (E : Table) (b : Nat) (C X : Table) (n r : Nat) : Prop :=
  visible E b C X n r ∧ C (row r) n ∧
    (∀ s, s < r → ¬ visible E b C X n s) ∧
    (∀ t, t < n → (∃ s, X t s) → ¬ E t n)

private theorem localStep {E C D X Y : Table} {b n : Nat} (past : Past X Y n)
    (same : b ≤ n → ∀ i, i ≤ n → ∀ m, m = n ∨ E n m → (C i m ↔ D i m)) :
    step E b C X n = step E b D Y n := by
  have vis (r : Nat) : visible E b C X n r ↔ visible E b D Y n r := by
    apply and_congr_right
    intro low
    apply and_congr_right
    intro le
    apply and_congr
    · apply forall_congr'
      intro t
      apply forall_congr'
      intro lt
      rw [past t lt]
    · apply exists_congr
      intro m
      apply and_congr_right
      exact same low _ (Nat.le_trans (coordinates r).1 le) m
  funext r
  apply propext
  unfold step
  rw [vis r]
  apply and_congr_right
  intro ready
  apply and_congr (same ready.1 _ (Nat.le_trans (coordinates r).1 ready.2.1) n (.inl rfl))
  apply and_congr
  · simp only [vis]
  · apply forall_congr'
    intro t
    apply forall_congr'
    intro lt
    rw [past t lt]

private def service (E : Table) (b : Nat) (C : Table) := trace (step E b C)
private def select (E : Table) (b : Nat) (C : Table) : SetN := fun n => ∃ r, service E b C n r

private theorem serviceRule (E : Table) (b : Nat) (C : Table) (n : Nat) :
    service E b C n = step E b C (service E b C) n :=
  fixed (T := step E b C) (fun _ _ _ p => localStep p (fun _ _ _ _ _ => Iff.rfl)) n

private theorem reads {W E : Table} {b : Nat} (past : HasPast W) (nested : Nested W)
    (cover : ∀ x, b ≤ x → ∀ y, E x y → W x y) : ReadsMask W (select E b) := by
  intro n C D same
  have eq : ∀ t, t ≤ n → service E b C t = service E b D t := by
    intro t
    induction t using Nat.strongRecOn with
    | ind t ih =>
      intro le
      rw [serviceRule E b C t, serviceRule E b D t]
      apply localStep
      · exact fun u hu => ih u hu (by omega)
      · intro low i _ m region
        apply same
        rcases region with ht | edge
        · subst m
          exact past n t le
        · exact nested t n le m (cover t low m edge)
  unfold select
  rw [eq n (Nat.le_refl n)]

/- Finitely many earlier decisions have a common bound on all their
   outgoing neighbors, even without a uniform bound on the row sizes. -/
private theorem earlyBound {E : Table} (finiteE : LocallyFinite E) (a : Nat) :
    ∃ k, ∀ t, t < a → ∀ m, E t m → m < k := by
  induction a with
  | zero => exact ⟨0, by intro t lt; omega⟩
  | succ a ih =>
    obtain ⟨k, earlier⟩ := ih
    obtain ⟨l, last⟩ := finiteE a
    refine ⟨max k l, ?_⟩
    intro t lt m edge
    by_cases h : t = a
    · subst t
      exact Nat.lt_of_lt_of_le (last m edge) (Nat.le_max_right k l)
    · exact Nat.lt_of_lt_of_le (earlier t (by omega) m edge) (Nat.le_max_left k l)

private theorem serveOne {E : Table} (finiteE : LocallyFinite E) (b : Nat)
    (C : Table) (r N : Nat)
    (older : ∀ n, N ≤ n → ∀ s, s < r → ¬ visible E b C (service E b C) n s)
    (freq : Often (C (row r))) : ∃ t, service E b C t r := by
  apply Classical.byContradiction
  intro missed
  let a := max N (max b r)
  obtain ⟨k, bound⟩ := earlyBound finiteE a
  obtain ⟨m, far, point⟩ := freq (max a k)
  have seen (t : Nat) (low : a ≤ t) (reach : m = t ∨ E t m) :
      visible E b C (service E b C) t r :=
    ⟨by omega, by omega, fun u _ hit => missed ⟨u, hit⟩, m, reach, point⟩
  apply missed
  refine ⟨m, ?_⟩
  rw [serviceRule E b C m]
  refine ⟨seen m (by omega) (.inl rfl), point, older m (by omega), ?_⟩
  rintro t lt ⟨s, hit⟩ edge
  have late : a ≤ t := Nat.le_of_not_lt (fun early => by
    have := bound t early m edge
    omega)
  by_cases eq : s = r
  · subst s
    exact missed ⟨t, hit⟩
  rw [serviceRule E b C t] at hit
  by_cases early : s < r
  · exact older t (by omega) s early hit.1
  · exact hit.2.2.1 r (by omega) (seen t late (.inr edge))

private theorem priority {E : Table} (finiteE : LocallyFinite E) (future : Forward E)
    (b : Nat) (C : Table) (r : Nat) :
    ∃ N, ∀ n, N ≤ n → ∀ s, s < r → ¬ visible E b C (service E b C) n s := by
  induction r with
  | zero => exact ⟨0, by intro n h s lt; omega⟩
  | succ r ih =>
    obtain ⟨N, older⟩ := ih
    have gone : ∃ k, ∀ n, k ≤ n → ¬ visible E b C (service E b C) n r := by
      by_cases freq : Often (C (row r))
      · obtain ⟨t, hit⟩ := serveOne finiteE b C r N older freq
        exact ⟨t+1, fun n le vis => vis.2.2.1 t le hit⟩
      · apply Classical.byContradiction
        intro no
        apply freq
        intro k
        apply Classical.byContradiction
        intro empty
        apply no
        refine ⟨k, ?_⟩
        rintro n low ⟨_, _, _, m, reach, point⟩
        apply empty
        refine ⟨m, ?_, point⟩
        rcases reach with eq | edge
        · exact eq.symm ▸ low
        · exact Nat.le_trans low (Nat.le_of_lt (future n m edge))
    obtain ⟨k, passed⟩ := gone
    refine ⟨max k N, ?_⟩
    intro n le s lt
    by_cases eq : s = r
    · subst s
      exact passed n (by omega)
    · exact older n (by omega) s (by omega)

private theorem recurrent {E : Table} (finiteE : LocallyFinite E) (future : Forward E)
    (b : Nat) (C : Table) : Hits C (select E b C) := by
  intro i freq k
  obtain ⟨r, hr⟩ := visits i k
  have right := (coordinates r).2
  rw [hr] at right
  have index : row r = i := by rw [row, hr]
  obtain ⟨N, older⟩ := priority finiteE future b C r
  obtain ⟨t, hit⟩ := serveOne finiteE b C r N older (by rwa [index])
  have tick := hit
  rw [serviceRule E b C t] at tick
  exact ⟨t, Nat.le_trans right tick.1.2.1, index ▸ tick.2.1, r, hit⟩

theorem sufficient {W E : Table} (finiteE : LocallyFinite E) (future : Forward E)
    («prefix» : HasPast W) (nested : Nested W) (fits : Covered W E) : Feasible W E := by
  obtain ⟨b, cover⟩ := fits
  refine ⟨select E b, reads «prefix» nested cover, fun C => ⟨recurrent finiteE future b C, 0, ?_⟩⟩
  rintro x y _ edge hx ⟨r, hy⟩
  rw [serviceRule E b C y] at hy
  exact hy.2.2.2 x (future x y edge) hx edge

end Masked
