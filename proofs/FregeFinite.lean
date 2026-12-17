/- Finite counting step of the common restriction argument. Lean 4.19, Init only.
   Indices below n enumerate equiprobable samples, with repetitions allowed.
   All gate indices, including auxiliary gates, belong to a fixed network. -/
set_option autoImplicit false
namespace FregeFinite

def mass (f : Nat → Nat) : Nat → Nat
  | 0 => 0
  | n+1 => mass f n + f n

def bit (p : Nat → Bool) (x : Nat) : Nat := if p x then 1 else 0

def alive (s : Nat → Bool) (bad : Nat → Nat → Bool) (x : Nat) : Nat → Bool
  | 0 => s x
  | i+1 => if bad i x then false else alive s bad x i

def loss (s p : Nat → Bool) (x : Nat) : Nat := if s x then bit p x else 0

theorem witness (s : Nat → Bool) (n : Nat) (h : 0 < mass (bit s) n) :
    ∃ x, x < n ∧ s x = true := by
  induction n with
  | zero => simp [mass] at h
  | succ n ih =>
    cases e : s n with
    | false =>
      have hb : bit s n = 0 := by simp [bit, e]
      rw [mass, hb, Nat.add_zero] at h
      cases ih h with
      | intro x hx => exact ⟨x, Nat.lt_succ_of_lt hx.1, hx.2⟩
    | true => exact ⟨n, Nat.lt_succ_self n, e⟩

theorem allClear (s : Nat → Bool) (bad : Nat → Nat → Bool) (x n : Nat) :
    alive s bad x n = true ↔ s x = true ∧ ∀ i, i < n → bad i x = false := by
  induction n with
  | zero => simp [alive]
  | succ n ih =>
    constructor
    · intro h
      cases e : bad n x <;> simp [alive, e, ih] at h
      refine ⟨h.1, ?_⟩
      intro i hi
      by_cases a : i = n
      · rw [a, e]
      · exact h.2 i (by omega)
    · intro h
      simp [alive, h.2 n (Nat.lt_succ_self n)]
      exact ih.mpr ⟨h.1, fun i hi => h.2 i (by omega)⟩

theorem charge (s : Nat → Bool) (bad : Nat → Nat → Bool) (x i : Nat)
    (h : ∀ j, alive s bad x j = true → s x = true) :
    bit (fun y => alive s bad y i) x ≤ bit (fun y => alive s bad y (i+1)) x + loss s (bad i) x := by
  cases ha : alive s bad x i with
  | false => simp [bit, ha]
  | true =>
    have hs := h i ha
    cases hb : bad i x <;> simp [bit, loss, alive, ha, hb, hs]

theorem addBound (n : Nat) (f g h : Nat → Nat) (p : ∀ x, x < n → f x ≤ g x + h x) :
    mass f n ≤ mass g n + mass h n := by
  induction n with
  | zero => simp [mass]
  | succ n ih =>
    have hprev := ih (fun x hx => p x (Nat.lt_succ_of_lt hx))
    have hlast := p n (Nat.lt_succ_self n)
    simp only [mass]
    omega

theorem accumulate (f : Nat → Nat) (n e : Nat)
    (h : ∀ i, i < n → f i ≤ f (i+1) + e) : f 0 ≤ f n + n * e := by
  induction n with
  | zero => simp
  | succ n ih =>
    have hn := Nat.lt_succ_self n
    have a := ih (fun i hi => h i (Nat.lt_trans hi hn))
    have step := h n hn
    rw [Nat.succ_mul]
    omega

theorem survivors (n d : Nat) (z : Nat → Nat) :
    n * (d+1) ≤ mass z n + mass (bit (fun x => decide (z x ≤ d))) n * (d+1) := by
  induction n with
  | zero => simp [mass]
  | succ n ih =>
    have step : d + 1 ≤ z n + bit (fun x => decide (z x ≤ d)) n * (d + 1) := by
      by_cases h : z n ≤ d <;> simp [bit, h] <;> omega
    simp only [mass, Nat.succ_mul, Nat.add_mul]
    omega

theorem productCap (u k v a b c : Nat) (hu : u ≤ a) (hk : k ≤ b) (hv : v ≤ c) :
    u*k+v ≤ a*b+c := by
  exact Nat.add_le_add (Nat.mul_le_mul hu hk) hv

theorem tail (u k v a b c r e : Nat) (h : a*b+c < u*k+v)
    (hu : a < u → r ≤ e) (hk : b < k → r ≤ e) (hv : c < v → r ≤ e) : r ≤ e := by
  by_cases ha : a < u
  · exact hu ha
  by_cases hb : b < k
  · exact hk hb
  by_cases hc : c < v
  · exact hv hc
  exact False.elim (Nat.not_le_of_gt h
    (productCap u k v a b c (by omega) (by omega) (by omega)))

theorem cubic (t l : Nat) :
    (t*l)*(t*(l*l))+(t*l)*(t*l) = t*t*(l*l*l+l*l) := by
  rw [Nat.mul_add]
  simp only [Nat.mul_assoc, Nat.mul_left_comm, Nat.mul_comm]

theorem slack (n d lost good gates fee : Nat)
    (a : n * (d+1) ≤ lost + good * (d+1))
    (b : lost + gates * fee * (d+1) < n * (d+1)) : gates * fee < good := by
  apply Nat.lt_of_not_ge
  intro h
  exact Nat.not_le_of_gt b (Nat.le_trans a
    (Nat.add_le_add (Nat.le_refl lost) (Nat.mul_le_mul_right (d+1) h)))

/- Each loss is counted only on acceptable outcomes. No independence of the
   individual gate events is assumed. -/
theorem unionCost (n gates fee : Nat) (s : Nat → Bool) (bad : Nat → Nat → Bool)
    (prices : ∀ i, i < gates → mass (loss s (bad i)) n ≤ fee) :
    mass (bit s) n ≤ mass (bit (fun x => alive s bad x gates)) n + gates * fee := by
  let f := fun j => mass (bit (fun x => alive s bad x j)) n
  have h : ∀ i, i < gates → f i ≤ f (i+1) + fee := by
    intro i hi
    have step := addBound n (bit (fun x => alive s bad x i))
      (bit (fun x => alive s bad x (i+1))) (loss s (bad i))
      (fun x _ => charge s bad x i (fun j hj => ((allClear s bad x j).mp hj).1))
    exact Nat.le_trans step (Nat.add_le_add (Nat.le_refl _) (prices i hi))
  exact accumulate f gates fee h

theorem oneOutcome (n gates fee : Nat) (s : Nat → Bool) (bad : Nat → Nat → Bool)
    (prices : ∀ i, i < gates → mass (loss s (bad i)) n ≤ fee)
    (extra : gates * fee < mass (bit s) n) :
    ∃ x, x < n ∧ s x = true ∧ ∀ i, i < gates → bad i x = false := by
  have h := unionCost n gates fee s bad prices
  have pos : 0 < mass (bit (fun x => alive s bad x gates)) n := by omega
  obtain ⟨x, hx, ok⟩ := witness (fun y => alive s bad y gates) n pos
  exact ⟨x, hx, (allClear s bad x gates).mp ok⟩

def accepts (z : Nat → Nat) (d x : Nat) : Bool := decide (z x ≤ d)

def cost (z : Nat → Nat) (d n : Nat) (live : Nat → Nat → Bool) (i : Nat) : Nat :=
  mass (loss (accepts z d) (live i)) n

def excess (u k v : Nat → Nat) (cap : Nat) (live : Nat → Nat → Bool) (i x : Nat) : Bool :=
  if cap < u i * k i + v i then live i x else false

theorem noLoss (s : Nat → Bool) (n : Nat) :
    mass (loss s (fun _ => false)) n = 0 := by
  induction n with
  | zero => rfl
  | succ n ih => simp [mass, ih, loss, bit]

theorem gateCost (n d fee a b c i : Nat) (z u k v : Nat → Nat) (live : Nat → Nat → Bool)
    (rows : a < u i → cost z d n live i ≤ fee)
    (withinRow : b < k i → cost z d n live i ≤ fee)
    (cross : c < v i → cost z d n live i ≤ fee) :
    cost z d n (excess u k v (a*b+c) live) i ≤ fee := by
  by_cases big : a*b+c < u i * k i + v i
  · have bound := tail (u i) (k i) (v i) a b c _ fee big rows withinRow cross
    have same : excess u k v (a*b+c) live i = live i := by
      funext x
      simp [excess, big]
    rw [cost, same]
    exact bound
  · have noneLive : excess u k v (a*b+c) live i = fun _ => false := by
      funext x
      simp [excess, big]
    rw [cost, noneLive, noLoss]
    exact Nat.zero_le _

/- This is the finite interface. The three bounds apply to the same success
   predicate, the same sample space and the same gate numbering. -/
theorem sharedSample (n gates d fee a b c : Nat) (z u k v : Nat → Nat)
    (live : Nat → Nat → Bool) (support : Nat → Nat → Nat)
    (budget : mass z n + gates * fee * (d+1) < n * (d+1))
    (rows : ∀ i, i < gates → a < u i → cost z d n live i ≤ fee)
    (withinRow : ∀ i, i < gates → b < k i → cost z d n live i ≤ fee)
    (cross : ∀ i, i < gates → c < v i → cost z d n live i ≤ fee)
    (size : ∀ i, i < gates → ∀ x, x < n → z x ≤ d →
      support i x ≤ if live i x then u i * k i + v i else 0) :
    ∃ x, x < n ∧ z x ≤ d ∧ ∀ i, i < gates → support i x ≤ a*b+c := by
  have spare : gates * fee < mass (bit (accepts z d)) n :=
    slack n d (mass z n) _ gates fee (survivors n d z) budget
  have prices := fun i hi => gateCost n d fee a b c i z u k v live
    (rows i hi) (withinRow i hi) (cross i hi)
  obtain ⟨x, hx, ok, clear⟩ := oneOutcome n gates fee (accepts z d)
    (excess u k v (a*b+c) live) prices spare
  have valid : z x ≤ d := of_decide_eq_true ok
  refine ⟨x, hx, valid, ?_⟩
  intro i hi
  have bound := size i hi x hx valid
  by_cases big : a*b+c < u i * k i + v i
  · have dead := clear i hi
    simp only [excess, if_pos big] at dead
    simp [dead] at bound
    omega
  · exact Nat.le_trans bound (by split <;> omega)

/- Integer scaling, without silently identifying a real logarithm with l. -/
theorem cubicSample (n gates d fee t l : Nat) (z u k v : Nat → Nat)
    (live : Nat → Nat → Bool) (support : Nat → Nat → Nat)
    (budget : mass z n + gates * fee * (d+1) < n * (d+1))
    (rows : ∀ i, i < gates → t*l < u i → cost z d n live i ≤ fee)
    (withinRow : ∀ i, i < gates → t*(l*l) < k i → cost z d n live i ≤ fee)
    (cross : ∀ i, i < gates → (t*l)*(t*l) < v i → cost z d n live i ≤ fee)
    (size : ∀ i, i < gates → ∀ x, x < n → z x ≤ d →
      support i x ≤ if live i x then u i * k i + v i else 0) :
    ∃ x, x < n ∧ z x ≤ d ∧ ∀ i, i < gates → support i x ≤ t*t*(l*l*l+l*l) := by
  have cert := sharedSample n gates d fee (t*l) (t*(l*l)) ((t*l)*(t*l))
    z u k v live support budget rows withinRow cross size
  rw [cubic] at cert
  exact cert

/- Sufficient slack when the mean deletion count is at most half of d and
   the union estimate consumes at most half of the sample space. -/
theorem halfBudget (n d lost gates fee : Nat) (positive : 0 < n)
    (mean : 2 * lost ≤ n * d) (tails : 2 * (gates * fee) ≤ n) :
    lost + gates * fee * (d+1) < n * (d+1) := by
  have h := Nat.mul_le_mul_right (d+1) tails
  rw [Nat.mul_assoc, Nat.mul_add n, Nat.mul_one] at h
  rw [Nat.mul_add n, Nat.mul_one]
  omega

end FregeFinite
