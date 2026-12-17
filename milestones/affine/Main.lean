import Std

namespace AffineError

def V : Nat → Type
  | 0 => Unit
  | n+1 => Bool × V n

def zero : (n : Nat) → V n
  | 0 => ()
  | n+1 => (false, zero n)

def add : (n : Nat) → V n → V n → V n
  | 0, _, _ => ()
  | n+1, (a,x), (b,y) => (a ^^ b, add n x y)

def chi : (n : Nat) → V n → V n → Int
  | 0, _, _ => 1
  | n+1, (a,x), (b,y) => if a && b then -(chi n x y) else chi n x y

def total : (n : Nat) → (V n → Int) → Int
  | 0, f => f ()
  | n+1, f => total n (fun x => f (false,x)) + total n (fun x => f (true,x))

variable {n : Nat}

theorem sum_add (f g : V n → Int) :
    total n (fun y => f y + g y) = total n f + total n g := by
  induction n with
  | zero => rfl
  | succ n ih => rw [total, total, total, ih, ih]; omega

theorem sum_mul (a : Int) (f : V n → Int) :
    total n (fun y => a * f y) = a * total n f := by
  induction n with
  | zero => rfl
  | succ n ih => rw [total, total, ih, ih, Int.mul_add]

theorem sum_mono {f g : V n → Int} (h : ∀ y, f y ≤ g y) : total n f ≤ total n g := by
  induction n with
  | zero => exact h ()
  | succ n ih =>
    rw [total, total]
    exact Int.add_le_add (ih fun y => h (false,y)) (ih fun y => h (true,y))

theorem sum_const (a : Int) : total n (fun _ => a) = 2^n * a := by
  induction n with
  | zero => simp [total]
  | succ n ih =>
    rw [total, ih, Int.pow_succ, Int.mul_comm _ 2, Int.mul_assoc]; omega

theorem sum_swap {m : Nat} (f : V n → V m → Int) :
    total n (fun x => total m (f x)) = total m (fun y => total n (fun x => f x y)) := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [total, ih, sum_add]

theorem shift (f : V n → Int) (z : V n) :
    total n (fun y => f (add n z y)) = total n f := by
  induction n with
  | zero => rfl
  | succ n ih =>
    obtain ⟨a,z⟩ := z
    cases a <;> simp only [total, add, Bool.false_xor, Bool.true_xor, Bool.not_false,
      Bool.not_true, ih (fun x => f (false,x)), ih (fun x => f (true,x)), Int.add_comm]

theorem add_cancel (z y : V n) : add n z (add n z y) = y := by
  induction n with
  | zero => cases y; rfl
  | succ n ih =>
    obtain ⟨a,z⟩ := z
    obtain ⟨b,y⟩ := y
    cases a <;> cases b <;> simp [add, ih]

theorem sign (x y : V n) : chi n x y = 1 ∨ chi n x y = -1 := by
  induction n with
  | zero => exact .inl rfl
  | succ n ih =>
    obtain ⟨a,x⟩ := x
    obtain ⟨b,y⟩ := y
    have := ih x y
    rw [chi]; split <;> omega

theorem character (x z y : V n) : chi n x (add n z y) = chi n x z * chi n x y := by
  induction n with
  | zero => simp [chi]
  | succ n ih =>
    obtain ⟨a,x⟩ := x
    obtain ⟨b,z⟩ := z
    obtain ⟨c,y⟩ := y
    cases a <;> cases b <;> cases c <;> simp [add, chi, ih, Int.neg_mul, Int.mul_neg]

def origin : (n : Nat) → V n → Bool
  | 0, _ => true
  | n+1, (b,y) => !b && origin n y

theorem origin_zero (y : V n) (h : origin n y = true) : y = zero n := by
  induction n with
  | zero => cases y; rfl
  | succ n ih =>
    obtain ⟨b,y⟩ := y
    simp [origin] at h
    rw [zero, h.1, ih y h.2]

theorem orthogonality (y : V n) :
    total n (fun x => chi n x y) = (if origin n y then 2^n else 0 : Int) := by
  induction n with
  | zero => cases y; simp [total, chi, origin]
  | succ n ih =>
    obtain ⟨b,y⟩ := y
    cases b
    · simp [total, chi, origin, ih, Int.pow_succ]
      split <;> omega
    · have e := sum_mul (-1) (fun x => chi n x y)
      simp at e
      simp [total, chi, origin, e] <;> omega

theorem spike (a : Int) :
    total n (fun y => if origin n y then a else 0) = a := by
  induction n with
  | zero => simp [total, origin]
  | succ n ih => simp [total, origin, ih, sum_const]


structure Certificate (n : Nat) where
  kernel : V n → Bool
  unit : kernel (zero n) = true
  invariant : ∀ z, kernel z = true → ∀ y, kernel (add n z y) = kernel y
  active : V n → Bool
  offset : V n → V n

def accepts (c : Certificate n) (x y : V n) : Bool :=
  c.active x && c.kernel (add n (c.offset x) y)

def mass (c : Certificate n) (x : V n) : Int :=
  total n (fun y => if c.kernel y then chi n x y else 0)

theorem mass_nonneg (c : Certificate n) (x : V n) : 0 ≤ mass c x := by
  by_cases h : ∀ z, c.kernel z = true → chi n x z = 1
  · rw [← show total n (fun _ => (0:Int)) = 0 by simp [sum_const]]
    apply sum_mono
    intro y
    split
    · rename_i hy
      rw [h y hy]; decide
    · exact Int.le_refl _
  · obtain ⟨z,hz,hn⟩ : ∃ z, c.kernel z = true ∧ chi n x z ≠ 1 := by
      apply Classical.byContradiction
      intro he
      exact h (fun z hz => Classical.byContradiction (fun hn => he ⟨z,hz,hn⟩))
    have neg := (sign x z).resolve_left hn
    let f := fun y => if c.kernel y then chi n x y else 0
    have eq : (fun y => f (add n z y)) = (fun y => (-1:Int) * f y) := by
      funext y
      simp only [f, c.invariant z hz, character, neg]
      split <;> simp
    have e := shift f z
    rw [eq, sum_mul, Int.neg_one_mul] at e
    change 0 ≤ total n f
    omega

theorem mass_total (c : Certificate n) : total n (mass c) = 2^n := by
  unfold mass
  rw [sum_swap (fun x y => if c.kernel y then chi n x y else 0)]
  have eq : (fun y => total n (fun x => if c.kernel y then chi n x y else 0)) =
      (fun y => if origin n y then (2:Int)^n else 0) := by
    funext y
    cases h : c.kernel y
    · have hx : origin n y = false := by
        cases hy : origin n y
        · rfl
        · rw [origin_zero y hy, c.unit] at h; contradiction
      simp [hx, sum_const]
    · simpa using orthogonality y
  rw [eq, spike]

def signed (c : Certificate n) (x y : V n) : Int :=
  if accepts c x y then chi n x y else 0

theorem fibre_bound (c : Certificate n) (x : V n) :
    total n (signed c x) ≤ mass c x := by
  have h := mass_nonneg c x
  cases act : c.active x
  · unfold signed; simpa [accepts, act, sum_const] using h
  · rw [← shift (signed c x) (c.offset x)]
    have eq : (fun y => signed c x (add n (c.offset x) y)) =
        (fun y => chi n x (c.offset x) * (if c.kernel y then chi n x y else 0)) := by
      funext y
      simp only [signed, accepts, act, Bool.true_and, add_cancel, character]
      split <;> simp
    rw [eq, sum_mul]
    change chi n x (c.offset x) * mass c x ≤ mass c x
    rcases sign x (c.offset x) with e | e <;> rw [e] <;> simp <;> omega

def pairs (f : V n → V n → Int) : Int := total n (fun x => total n (f x))

theorem one_certificate (c : Certificate n) : pairs (signed c) ≤ 2^n := by
  rw [← mass_total c]
  exact sum_mono (fibre_bound c)

theorem pairs_add (f g : V n → V n → Int) :
    pairs (fun x y => f x y + g x y) = pairs f + pairs g := by
  simp only [pairs, sum_add]

theorem pairs_mul (a : Int) (f : V n → V n → Int) :
    pairs (fun x y => a * f x y) = a * pairs f := by
  simp only [pairs, sum_mul]

def count (cs : List (Certificate n)) (x y : V n) : Int :=
  ((cs.filter (fun c => accepts c x y)).length : Int)

theorem many_certificates (cs : List (Certificate n)) :
    pairs (fun x y => chi n x y * count cs x y) ≤ cs.length * 2^n := by
  induction cs with
  | nil => simp [count, pairs, sum_const]
  | cons c cs ih =>
    have eq : (fun x y => chi n x y * count (c :: cs) x y) =
        (fun x y => signed c x y + chi n x y * count cs x y) := by
      funext x y
      cases h : accepts c x y <;> simp [count, signed, List.filter_cons, h, Int.mul_add, Int.add_comm]
    rw [eq, pairs_add]
    have h := one_certificate c
    simp only [List.length_cons, Int.natCast_add, Int.natCast_one, Int.add_mul, Int.one_mul]
    omega

def missed (cs : List (Certificate n)) (x y : V n) : Int :=
  if chi n x y = 1 ∧ count cs x y = 0 then 1 else 0

def falsePositive (cs : List (Certificate n)) (x y : V n) : Int :=
  if chi n x y = -1 ∧ count cs x y > 0 then 1 else 0

theorem positive_twice (n : Nat) :
    pairs (fun x y => 1 + chi n x y) = (2:Int)^n * 2^n + 2^n := by
  rw [pairs_add (fun _ _ => 1) (chi n)]
  simp only [pairs, sum_const, Int.mul_one]
  rw [sum_swap (chi n)]
  simp only [orthogonality, spike]

theorem weighted_error (cs : List (Certificate n)) (D : Nat)
    (bound : ∀ x y, chi n x y = -1 → count cs x y ≤ D) :
    (2:Int)^n * 2^n + 2^n ≤
      2 * (cs.length * (2:Int)^n + pairs (missed cs) + D * pairs (falsePositive cs)) := by
  have pt (x y : V n) :
      1 + chi n x y ≤ 2 * (chi n x y * count cs x y + missed cs x y +
        D * falsePositive cs x y) := by
    have nonneg : 0 ≤ count cs x y := by unfold count; omega
    rcases sign x y with e | e
    · by_cases t : count cs x y = 0 <;>
        simp [missed, falsePositive, e, t] <;> omega
    · have cap := bound x y e
      by_cases t : 0 < count cs x y <;>
        simp [missed, falsePositive, e, t] <;> omega
  have h : pairs (fun x y => 1 + chi n x y) ≤
      pairs (fun x y => 2 * (chi n x y * count cs x y + missed cs x y +
        D * falsePositive cs x y)) :=
    sum_mono (fun x => sum_mono (pt x))
  rw [positive_twice, pairs_mul, pairs_add, pairs_add,
    pairs_mul (D : Int) (falsePositive cs)] at h
  have := many_certificates cs
  omega

end AffineError
