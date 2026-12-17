
/- Read masks and directed conflict sets. Both are indexed by decision time.
   A row of the mask names columns, never the rows of the input table. -/
set_option autoImplicit false
namespace Masked
open Preview

def LocallyFinite (A : Table) : Prop :=
  ∀ n, ∃ k, ∀ m, A n m → m < k

def Forward (E : Table) : Prop :=
  ∀ x y, E x y → x < y

def HasPast (W : Table) : Prop :=
  ∀ n m, m ≤ n → W n m

def Nested (W : Table) : Prop :=
  ∀ a b, a ≤ b → ∀ m, W a m → W b m

def Covered (W E : Table) : Prop :=
  ∃ b, ∀ x, b ≤ x → ∀ y, E x y → W x y

def ReadsMask (W : Table) (F : Table → SetN) : Prop :=
  ∀ n C D, (∀ i m, W n m → (C i m ↔ D i m)) → (F C n ↔ F D n)

def SafeTail (E : Table) (S : SetN) (k : Nat) : Prop :=
  ∀ x y, k ≤ x → E x y → S x → S y → False

def Feasible (W E : Table) : Prop :=
  ∃ F : Table → SetN, ReadsMask W F ∧ ∀ C, Hits C (F C) ∧ ∃ k, SafeTail E (F C) k

end Masked
