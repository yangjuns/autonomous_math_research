/-
Finite preview and recurrent hitting. Rows and columns start at zero.
Only statements about arbitrary predicates are intended.
-/
set_option autoImplicit false
namespace Preview

abbrev SetN := Nat → Prop
abbrev Table := Nat → SetN
def Often (P : SetN) : Prop := ∀ k, ∃ n, k ≤ n ∧ P n
def Hits (C : Table) (S : SetN) : Prop :=
  ∀ i, Often (C i) → Often (fun n => C i n ∧ S n)
def Spaced (G : Nat → Nat) (S : SetN) (k : Nat) : Prop :=
  ∀ x y, k ≤ x → x < y → S x → S y → G x < y

/-- The value at n uses columns through H n, inclusive. No row bound is imposed. -/
def Reads (H : Nat → Nat) (F : Table → SetN) : Prop :=
  ∀ n C D, (∀ i m, m ≤ H n → (C i m ↔ D i m)) → (F C n ↔ F D n)

def Possible (H G : Nat → Nat) : Prop :=
  ∃ F : Table → SetN, Reads H F ∧ ∀ C, Hits C (F C) ∧ ∃ k, Spaced G (F C) k

def Rising (H : Nat → Nat) : Prop := ∀ a b, a ≤ b → H a ≤ H b

/- One time-indexed fixed point will serve for both the output and the input. -/
def Past (X Y : Table) (n : Nat) : Prop := ∀ t, t < n → X t = Y t
def Causal (T : Table → Table) : Prop := ∀ n X Y, Past X Y n → T X n = T Y n

def fill (T : Table → Table) : Nat → Table
  | 0 => fun _ _ => False
  | n+1 => fun m => if m = n then T (fill T n) m else fill T n m

def trace (T : Table → Table) : Table := fun n => T (fill T n) n

theorem builtPrefix (T : Table → Table) (n : Nat) : Past (fill T n) (trace T) n := by
  induction n with
  | zero => intro t h; omega
  | succ n ih =>
    intro t h
    by_cases he : t = n
    · subst t
      simp [fill, trace]
    · simpa only [fill, if_neg he] using ih t (by omega)

theorem fixed {T : Table → Table} (h : Causal T) (n : Nat) :
    trace T n = T (trace T) n := h n _ _ (builtPrefix T n)

/-- Construct the input one column at a time. Only rows 0 and 1 are used. -/
def against (F : Table → SetN) (H G : Nat → Nat) (X : Table) (t i : Nat) : Prop :=
  (i = 0 ∧ H t < G t) ∨
  (i = 1 ∧ ∃ x, H x < G x ∧ G x = t ∧ F (fun j u => X u j) x)

theorem causalInput {F : Table → SetN} {H : Nat → Nat} (reads : Reads H F)
    (G : Nat → Nat) : Causal (against F H G) := by
  intro t X Y old
  funext i
  apply propext
  unfold against
  apply or_congr Iff.rfl
  apply and_congr Iff.rfl
  apply exists_congr
  intro x
  apply and_congr_right
  intro lt
  apply and_congr_right
  intro eq
  apply reads
  intro j m hm
  rw [old m (by omega)]

theorem necessary {H G : Nat → Nat} (now : ∀ x, x ≤ H x) (h : Possible H G) :
    ∃ b, ∀ x, b ≤ x → G x ≤ H x := by
  obtain ⟨F, reads, good⟩ := h
  let X := trace (against F H G)
  let C : Table := fun i t => X t i
  have spec (i t : Nat) : C i t ↔
      (i = 0 ∧ H t < G t) ∨ (i = 1 ∧ ∃ x, H x < G x ∧ G x = t ∧ F C x) := by
    change trace (against F H G) t i ↔ _
    rw [fixed (causalInput reads G) t]
    rfl
  obtain ⟨hit, k, gap⟩ := good C
  apply Classical.byContradiction
  intro bad
  have first : Often (C 0) := by
    intro b
    apply Classical.byContradiction
    intro no
    apply bad
    refine ⟨b, fun x hx => Nat.le_of_not_lt ?_⟩
    exact fun e => no ⟨x, hx, (spec 0 x).mpr (.inl ⟨rfl, e⟩)⟩
  have second : Often (C 1) := by
    intro b
    obtain ⟨x, hx, hc, hs⟩ := hit 0 first b
    have short : H x < G x := by simpa using (spec 0 x).mp hc
    exact ⟨G x, by have := now x; omega, (spec 1 _).mpr (.inr ⟨rfl, x, short, rfl, hs⟩)⟩
  have bound : ∀ a, ∃ b, ∀ x, x < a → G x < b := by
    intro a
    induction a with
    | zero => exact ⟨0, by intro x hx; omega⟩
    | succ a ih =>
      obtain ⟨b, hb⟩ := ih
      exact ⟨max b (G a + 1), by
        intro x hx
        by_cases e : x = a
        · subst x; omega
        · have := hb x (by omega)
          omega⟩
  obtain ⟨b, hb⟩ := bound k
  obtain ⟨y, hy, hc, hs⟩ := hit 1 second b
  obtain ⟨x, short, eq, chosen⟩ : ∃ x, H x < G x ∧ G x = y ∧ F C x := by
    simpa using (spec 1 y).mp hc
  have ge : k ≤ x := Nat.le_of_not_lt (fun lt => by have := hb x lt; omega)
  have := gap x y ge (by have := now x; omega) chosen hs
  omega

/- The diagonal enumeration from the previous note. Each row has requests
   with arbitrarily large indices. -/
def visit : Nat → Nat × Nat
  | 0 => (0, 0)
  | n + 1 =>
    match visit n with
    | (0, b) => (b+1, 0)
    | (a+1, b) => (a, b+1)

theorem along (a b : Nat) (h : ∃ n, visit n = (a+b, 0)) :
    ∃ n, visit n = (a, b) := by
  induction b generalizing a with
  | zero => exact h
  | succ b ih =>
    obtain ⟨n, hn⟩ := ih (a+1) (by rwa [show a+1+b = a+(b+1) by omega])
    exact ⟨n+1, by rw [visit, hn]⟩

theorem visits (a b : Nat) : ∃ n, visit n = (a, b) := by
  apply along
  generalize a + b = m
  induction m with
  | zero => exact ⟨0, rfl⟩
  | succ m ih =>
    obtain ⟨n, hn⟩ := along 0 m (by simpa using ih)
    exact ⟨n+1, by rw [visit, hn]⟩

theorem coordinates (s : Nat) : (visit s).1 ≤ s ∧ (visit s).2 ≤ s := by
  induction s with
  | zero => exact ⟨Nat.le_refl 0, Nat.le_refl 0⟩
  | succ s ih =>
    rw [visit]
    cases h : visit s with
    | mk a b =>
      rw [h] at ih
      cases a <;> simp only at ih ⊢ <;> omega

def row (s : Nat) : Nat := (visit s).1

def Visible (H : Nat → Nat) (C X : Table) (n r : Nat) : Prop :=
  r ≤ n ∧ (∀ t, t < n → ¬ X t r) ∧ ∃ m, n ≤ m ∧ m ≤ H n ∧ C (row r) m

def Next (H : Nat → Nat) (C X : Table) (n r : Nat) : Prop :=
  Visible H C X n r ∧ C (row r) n ∧
  (∀ s, s < r → ¬ Visible H C X n s) ∧
  (∀ t, t < n → (∃ s, X t s) → H t < n)

theorem localStep {H : Nat → Nat} {C D X Y : Table} {n : Nat}
    (now : n ≤ H n) (past : Past X Y n)
    (same : ∀ i, i ≤ n → ∀ m, m ≤ H n → (C i m ↔ D i m)) :
    Next H C X n = Next H D Y n := by
  have vis (r : Nat) : Visible H C X n r ↔ Visible H D Y n r := by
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
      apply and_congr Iff.rfl
      apply and_congr_right
      intro hi
      exact same _ (Nat.le_trans (coordinates r).1 le) m hi
  funext r
  apply propext
  by_cases le : r ≤ n
  · apply and_congr (vis r)
    apply and_congr (same _ (Nat.le_trans (coordinates r).1 le) n now)
    apply and_congr
    · simp only [vis]
    · apply forall_congr'
      intro t
      apply forall_congr'
      intro lt
      rw [past t lt]
  · simp [Next, Visible, le]

def service (H : Nat → Nat) (C : Table) := trace (Next H C)
def select (H : Nat → Nat) (C : Table) : SetN := fun n => ∃ r, service H C n r

theorem serviceRule {H : Nat → Nat} (now : ∀ x, x ≤ H x) (C : Table) (n : Nat) :
    service H C n = Next H C (service H C) n :=
  fixed (T := Next H C) (fun t _ _ p => localStep (now t) p (fun _ _ _ _ => Iff.rfl)) n

theorem localSelection {H : Nat → Nat} (now : ∀ x, x ≤ H x) (rise : Rising H)
    (n : Nat) (C D : Table)
    (same : ∀ i, i ≤ n → ∀ m, m ≤ H n → (C i m ↔ D i m)) :
    select H C n ↔ select H D n := by
  have eq : ∀ t, t ≤ n → service H C t = service H D t := by
    intro t
    induction t using Nat.strongRecOn with
    | ind t ih =>
      intro le
      rw [serviceRule now C t, serviceRule now D t]
      apply localStep (now t)
      · exact fun u hu => ih u hu (by omega)
      · exact fun i hi m hm => same i (by omega) m (Nat.le_trans hm (rise _ _ le))
  unfold select
  rw [eq n (Nat.le_refl n)]

theorem spacing {H : Nat → Nat} (now : ∀ x, x ≤ H x) (C : Table) :
    Spaced H (select H C) 0 := by
  rintro x y _ lt hx ⟨r, hy⟩
  rw [serviceRule now C y] at hy
  exact hy.2.2.2 x lt hx

/-- A request that keeps seeing points cannot wait forever after all
    requests of higher priority have disappeared from view. -/
theorem serveOne {H : Nat → Nat} (now : ∀ x, x ≤ H x) (rise : Rising H)
    (C : Table) (r N : Nat)
    (older : ∀ n, N ≤ n → ∀ s, s < r → ¬ Visible H C (service H C) n s)
    (freq : Often (C (row r))) : ∃ t, service H C t r := by
  apply Classical.byContradiction
  intro missed
  obtain ⟨m, far, point⟩ := freq (H (max N r) + 1)
  have large := now (max N r)
  have seen (n : Nat) (le : n ≤ m) (visible : m ≤ H n) :
      Visible H C (service H C) n r := by
    have low : max N r < n := Nat.lt_of_not_ge (fun e => by
      have := rise _ _ e
      omega)
    exact ⟨by omega, fun t _ hit => missed ⟨t, hit⟩, m, le, visible, point⟩
  apply missed
  refine ⟨m, ?_⟩
  rw [serviceRule now C m]
  refine ⟨seen m (Nat.le_refl m) (now m), point, older m (by omega), ?_⟩
  rintro t lt ⟨s, hit⟩
  apply Nat.lt_of_not_ge
  intro block
  have low : max N r < t := Nat.lt_of_not_ge (fun e => by
    have := rise _ _ e
    omega)
  have ne : s ≠ r := by
    intro eq
    subst s
    exact missed ⟨t, hit⟩
  rw [serviceRule now C t] at hit
  by_cases early : s < r
  · exact older t (by omega) s early hit.1
  · exact hit.2.2.1 r (by omega) (seen t (by omega) block)

theorem priority {H : Nat → Nat} (now : ∀ x, x ≤ H x) (rise : Rising H)
    (C : Table) (r : Nat) :
    ∃ N, ∀ n, N ≤ n → ∀ s, s < r → ¬ Visible H C (service H C) n s := by
  induction r with
  | zero => exact ⟨0, by intro n h s lt; omega⟩
  | succ r ih =>
    obtain ⟨N, older⟩ := ih
    have gone : ∃ k, ∀ n, k ≤ n → ¬ Visible H C (service H C) n r := by
      by_cases f : Often (C (row r))
      · obtain ⟨t, hit⟩ := serveOne now rise C r N older f
        exact ⟨t+1, fun n le vis => vis.2.1 t le hit⟩
      · apply Classical.byContradiction
        intro no
        apply f
        intro k
        apply Classical.byContradiction
        intro empty
        apply no
        refine ⟨k, ?_⟩
        rintro n low ⟨_, _, m, le, _, hm⟩
        exact empty ⟨m, by omega, hm⟩
    obtain ⟨k, past⟩ := gone
    refine ⟨max k N, ?_⟩
    intro n le s lt
    by_cases eq : s = r
    · subst s
      exact past n (by omega)
    · exact older n (by omega) s (by omega)

theorem recurrent {H : Nat → Nat} (now : ∀ x, x ≤ H x) (rise : Rising H)
    (C : Table) : Hits C (select H C) := by
  intro i freq k
  obtain ⟨r, hr⟩ := visits i k
  have right := (coordinates r).2
  rw [hr] at right
  have index : row r = i := by rw [row, hr]
  obtain ⟨N, older⟩ := priority now rise C r
  obtain ⟨t, hit⟩ := serveOne now rise C r N older (by rwa [index])
  have tick := hit
  rw [serviceRule now C t] at tick
  exact ⟨t, Nat.le_trans right tick.1.1, index ▸ tick.2.1, r, hit⟩

theorem exactPreview (H G : Nat → Nat) (now : ∀ x, x ≤ H x) (rise : Rising H) :
    Possible H G ↔ ∃ b, ∀ x, b ≤ x → G x ≤ H x := by
  refine ⟨necessary now, ?_⟩
  rintro ⟨b, fits⟩
  refine ⟨select H, ?_, fun C => ⟨recurrent now rise C, b, ?_⟩⟩
  · intro n C D same
    exact localSelection now rise n C D (fun i _ => same i)
  · intro x y low lt hx hy
    exact Nat.lt_of_le_of_lt (fits x low) (spacing now C x y (Nat.zero_le x) lt hx hy)

end Preview
