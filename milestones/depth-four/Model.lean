import Reduction
namespace WidthFive
abbrev Formula := List Row
def WidthFiveCNF (F : Formula) : Prop :=
  ∀ C ∈ F, C.length ≤ 5 ∧ (C.map Prod.fst).Nodup
def Adaptive4 (F : Formula) : Prop :=
  ∃ (r : Nat) (y : Bool → Nat) (q : Bool → Bool → Nat) (f : Bool → Bool → Bool → Nat),
    (∀ a b c, [f a b c, q a b, y a, r].Nodup) ∧
    ∀ a b c d : Bool, ∀ C ∈ F,
      Qualifies C [(f a b c,d),(q a b,c),(y a,b),(r,a)]
def FixedFor (F : Formula) (S : List Nat) : Prop :=
  ∀ C ∈ F, (Unset C S).length ≤ 2
end WidthFive
