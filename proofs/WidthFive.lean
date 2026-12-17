import Std

/- The local transversal lower bound. True marks an omitted label.
   In a cube the common coordinate c is always the last argument. -/
namespace WidthFive

abbrev Cube := Bool → Bool → Bool → Bool

def row (A : Cube) (y c : Bool) : Nat :=
  (A false y c).toNat + (A true y c).toNat

def size (A : Cube) : Nat :=
  row A false false + row A false true + row A true false + row A true true

def free (A : Cube) : Prop :=
  ∀ x y c, A x y c = true →
    A (!x) y c = false ∧ A x (!y) c = false ∧ A x y (!c) = false

def swap (A : Cube) : Cube := fun x y c => A y x c

theorem swapFree {A : Cube} (h : free A) : free (swap A) := by
  intro x y c e
  obtain ⟨p, q, r⟩ := h y x c e
  exact ⟨q, p, r⟩

theorem swapSize (A : Cube) : size (swap A) = size A := by
  unfold size row swap
  omega

theorem rowBound {A : Cube} (h : free A) (y c : Bool) : row A y c ≤ 1 := by
  unfold row
  cases e : A false y c
  · cases A true y c <;> decide
  · rw [(show A true y c = false from (h false y c e).1)]
    decide

theorem cubeBound {A : Cube} (h : free A) : size A ≤ 4 := by
  unfold size
  have := rowBound h false false
  have := rowBound h false true
  have := rowBound h true false
  have := rowBound h true true
  omega

theorem fullRow {A : Cube} (h : free A) (n : size A = 4) (y c : Bool) :
    A false y c = true ∨ A true y c = true := by
  have r : row A y c = 1 := by
    unfold size at n
    have := rowBound h false false
    have := rowBound h false true
    have := rowBound h true false
    have := rowBound h true true
    cases y <;> cases c <;> omega
  unfold row at r
  cases e : A false y c <;> cases f : A true y c <;> simp_all

theorem other {A : Cube} (h : free A) (n : size A = 4) (x y c : Bool)
    (e : A x y c = false) : A (!x) y c = true := by
  have := fullRow h n y c
  cases x <;> simp_all

theorem antipodal {A : Cube} (h : free A) (n : size A = 4) (x y c : Bool) :
    A x y c = true ∨ A (!x) (!y) (!c) = true := by
  cases e : A x y c
  · right
    have p := other h n x y c e
    have q := other h n (!x) (!y) c (h _ _ _ p).2.1
    simpa using other h n (!(!x)) (!y) (!c) (h _ _ _ q).2.2
  · exact Or.inl rfl

-- The two triples below have guards (x,d) and (y,d), respectively.
def mixed (A B C : Cube) : Prop :=
  ∀ x y d c, B x d c = true → C y d (!c) = true →
    A x (!y) (!c) = false ∧ A (!x) y c = false

theorem projection {A B C : Cube} (ha : free A) (hb : free B) (hc : free C)
    (n : size A = 4) (m : mixed A B C) (d c : Bool) :
    row B d c + row C d (!c) ≤ 1 := by
  have clash (x y : Bool) (p : B x d c = true) (q : C y d (!c) = true) : False := by
    obtain ⟨u, v⟩ := m x y d c p q
    have := antipodal ha n x (!y) (!c)
    simp [u, v] at this
  have p := rowBound hb d c
  have q := rowBound hc d (!c)
  by_cases e : ∃ x, B x d c = true
  · obtain ⟨x, hx⟩ := e
    have zero (y : Bool) : C y d (!c) = false := by
      cases f : C y d (!c)
      · rfl
      · exact False.elim (clash x y hx f)
    simp [row, zero] at q ⊢
    exact p
  · simp only [not_exists, Bool.not_eq_true] at e
    simpa [row, e] using q

theorem fullBound {A B C : Cube} (ha : free A) (hb : free B) (hc : free C)
    (n : size A = 4) (m : mixed A B C) : size B + size C ≤ 4 := by
  have p := projection ha hb hc n m false false
  have q := projection ha hb hc n m false true
  have r := projection ha hb hc n m true false
  have s := projection ha hb hc n m true true
  simp only [Bool.not_false, Bool.not_true] at p q r s
  unfold size
  omega

theorem transversal {A B C : Cube} (ha : free A) (hb : free B) (hc : free C)
    (ma : mixed A B C) (mb : mixed B A (swap C)) (mc : mixed C (swap A) (swap B)) :
    size A + size B + size C ≤ 9 := by
  have := cubeBound ha
  have := cubeBound hb
  have := cubeBound hc
  have a := fun n => fullBound ha hb hc n ma
  have b := fun n => fullBound hb ha (swapFree hc) n mb
  have c := fun n => fullBound hc (swapFree ha) (swapFree hb) n mc
  simp only [swapSize] at b c
  omega

#print axioms transversal
end WidthFive
