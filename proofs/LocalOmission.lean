/- Structural part of the shortest missing proof argument.
   The type F contains only the formulas under consideration. No complexity
   class, algorithm for finding a missing proof, or completeness is assumed. -/
set_option autoImplicit false
namespace LocalOmission

structure Frame (F : Type) where
  bits : F → Nat
  rank : F → Nat
  valid : F → Prop
  base : F → Prop
  branch : F → F → F → Prop

variable {F : Type} (D : Frame F)

def Legal : Prop :=
  ∀ f g h, D.branch f g h →
    D.bits g = D.bits f ∧ D.bits h = D.bits f ∧
    D.rank g < D.rank f ∧ D.rank h < D.rank f ∧
    (D.valid f ↔ D.valid g ∧ D.valid h)

def TotalOnTruth : Prop :=
  ∀ f, D.valid f → ¬ D.base f → ∃ g h, D.branch f g h

def Missing (C : F → Prop) (n : Nat) : Prop :=
  ∃ f, D.bits f = n ∧ D.valid f ∧ ¬ C f

def Defect (C : F → Prop) (n : Nat) : Prop :=
  (∃ f, D.bits f = n ∧ D.valid f ∧ D.base f ∧ ¬ C f) ∨
  (∃ f g h, D.bits f = n ∧ D.branch f g h ∧ C g ∧ C h ∧ ¬ C f)

/- No soundness needed to descend from an already known omission. -/
theorem descend (C : F → Prop) (law : Legal D) (full : TotalOnTruth D)
    (n : Nat) (missing : Missing D C n) : Defect D C n := by
  obtain ⟨f, hn, ht, hc⟩ := missing
  suffices ∀ r x, D.rank x = r → D.bits x = n → D.valid x → ¬ C x → Defect D C n from
    this _ f rfl hn ht hc
  intro r
  induction r using Nat.strongRecOn with
  | ind r prev =>
    intro x hr hlen hx no
    by_cases b : D.base x
    · exact Or.inl ⟨x, hlen, hx, b, no⟩
    obtain ⟨g,h,split⟩ := full x hx b
    obtain ⟨lg,lh,rg,rh,v⟩ := law x g h split
    obtain ⟨vg,vh⟩ := v.mp hx
    by_cases cg : C g
    · by_cases ch : C h
      · exact Or.inr ⟨x,g,h,hlen,split,cg,ch,no⟩
      · exact prev _ (hr ▸ rh) h rfl (lh.trans hlen) vh ch
    · exact prev _ (hr ▸ rg) g rfl (lg.trans hlen) vg cg

theorem reflect (C : F → Prop) (law : Legal D) (sound : ∀ f, C f → D.valid f)
    (n : Nat) (gap : Defect D C n) : Missing D C n := by
  rcases gap with ⟨f,hn,ht,_,no⟩ | ⟨f,g,h,hn,b,cg,ch,no⟩
  · exact ⟨f,hn,ht,no⟩
  · obtain ⟨_,_,_,_,v⟩ := law f g h b
    exact ⟨f,hn,v.mpr ⟨sound g cg,sound h ch⟩,no⟩

def Short (R : F → List Bool → Prop) (q : Nat → Nat) (f : F) : Prop :=
  ∃ p, p.length ≤ q (D.bits f) ∧ R f p

theorem localized (law : Legal D) (full : TotalOnTruth D)
    (R : F → List Bool → Prop) (q : Nat → Nat) (sound : ∀ f p, R f p → D.valid f)
    (n : Nat) : Missing D (Short D R q) n ↔ Defect D (Short D R q) n := by
  apply Iff.intro (descend D _ law full n)
  apply reflect D _ law
  rintro f ⟨p,_,checked⟩
  exact sound f p checked

/- The negative part of either defect remains a universal condition. -/
theorem noShort (R : F → List Bool → Prop) (q : Nat → Nat) (f : F) :
    (¬ Short D R q f) ↔ ∀ p, p.length ≤ q (D.bits f) → ¬ R f p := by
  constructor
  · exact fun no p len ok => no ⟨p,len,ok⟩
  · rintro all ⟨p,len,ok⟩
    exact all p len ok

inductive Node where
  | a | b | d
open Node

def partialTree : Frame Node where
  bits := fun _ => 2
  rank := fun x => match x with | a => 0 | _ => 1
  valid := fun _ => True
  base := fun x => x = a
  branch := fun f g h => f = d ∧ g = a ∧ h = a

theorem uncovered :
    Legal partialTree ∧ (¬ TotalOnTruth partialTree) ∧
    (∀ f, f ≠ b → partialTree.valid f) ∧
    Missing partialTree (fun f => f ≠ b) 2 ∧ ¬ Defect partialTree (fun f => f ≠ b) 2 := by
  refine ⟨?_,?_,fun _ _ => trivial,⟨b,rfl,trivial,fun hb => hb rfl⟩,?_⟩
  · rintro f g h ⟨rfl,rfl,rfl⟩
    exact ⟨rfl,rfl,Nat.zero_lt_one,Nat.zero_lt_one,iff_of_true trivial ⟨trivial,trivial⟩⟩
  · intro total
    obtain ⟨g,h,ne,_⟩ := total b trivial (by intro e; cases e)
    cases ne
  · rintro (⟨f,_,_,e,no⟩ | ⟨f,g,h,_,⟨e,_,_⟩,_,_,no⟩)
    · exact no (by rw [show f = a from e]; intro hb; cases hb)
    · exact no (by rw [e]; intro hb; cases hb)

end LocalOmission
