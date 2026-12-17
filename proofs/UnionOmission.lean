import LocalOmission

/- A finite list of participating systems is fixed for each application.
   Membership ignores repetitions. The labels may be instantiated with
   LocalOmission.Short. No decision procedure for a label is assumed. -/
set_option autoImplicit false
namespace UnionOmission
open LocalOmission

variable {F I : Type}

def Joined (ids : List I) (C : I → F → Prop) (x : F) : Prop :=
  ∃ i ∈ ids, C i x

def AtBase (D : Frame F) (P : F → Prop) (f : F) : Prop :=
  D.valid f ∧ D.base f ∧ ¬ P f

def AtBranch (D : Frame F) (P : F → Prop) (f g h : F) : Prop :=
  D.branch f g h ∧ P g ∧ P h ∧ ¬ P f

/- A base may also have a decomposition. A parent may have several. -/
def AtVertex (D : Frame F) (P : F → Prop) (f : F) : Prop :=
  AtBase D P f ∨ ∃ g h, AtBranch D P f g h

def Sound (D : Frame F) (ids : List I) (C : I → F → Prop) : Prop :=
  ∀ i ∈ ids, ∀ x, C i x → D.valid x

def Comparable (D : Frame F) (ids : List I) (C : I → F → Prop) : Prop :=
  ∀ f g h, D.valid f → D.branch f g h →
    (∀ i ∈ ids, C i g → C i h) ∨ (∀ i ∈ ids, C i h → C i g)

variable {D : Frame F} {ids : List I} {C : I → F → Prop} {f g h : F} {n : Nat}

theorem defectAtLength (D : Frame F) (P : F → Prop) (n : Nat) :
    Defect D P n ↔ ∃ f, D.bits f = n ∧ AtVertex D P f := by
  constructor
  · rintro (⟨x, len, gap⟩ | ⟨x, y, z, len, gap⟩)
    · exact ⟨x, len, Or.inl gap⟩
    · exact ⟨x, len, Or.inr ⟨y, z, gap⟩⟩
  · rintro ⟨x, len, gap | ⟨y, z, gap⟩⟩
    · exact Or.inl ⟨x, len, gap⟩
    · exact Or.inr ⟨x, y, z, len, gap⟩

/- The pointwise tests need no truth or rank assumptions on the labels. -/
theorem allAtBase (gap : AtBase D (Joined ids C) f) :
    ∀ i ∈ ids, AtBase D (C i) f := by
  intro i hi
  exact ⟨gap.1, gap.2.1, fun cf => gap.2.2 ⟨i, hi, cf⟩⟩

theorem branchMember (gap : AtBranch D (Joined ids C) f g h) {i : I} (hi : i ∈ ids) :
    AtBranch D (C i) f g h ↔ C i g ∧ C i h := by
  constructor
  · exact fun a => ⟨a.2.1, a.2.2.1⟩
  · rintro ⟨cg, ch⟩
    exact ⟨gap.1, cg, ch, fun cf => gap.2.2.2 ⟨i, hi, cf⟩⟩

theorem branchIntersection (gap : AtBranch D (Joined ids C) f g h) :
    (∃ i ∈ ids, AtBranch D (C i) f g h) ↔ ∃ i ∈ ids, C i g ∧ C i h := by
  constructor
  · rintro ⟨i, hi, a⟩
    exact ⟨i, hi, (branchMember gap hi).mp a⟩
  · rintro ⟨i, hi, both⟩
    exact ⟨i, hi, (branchMember gap hi).mpr both⟩

theorem unionOnlyBranch :
    (AtBranch D (Joined ids C) f g h ∧ ¬ ∃ i ∈ ids, AtBranch D (C i) f g h) ↔
    (D.branch f g h ∧ ¬ Joined ids C f ∧ Joined ids C g ∧ Joined ids C h ∧
      ¬ ∃ i ∈ ids, C i g ∧ C i h) := by
  constructor
  · rintro ⟨gap, none⟩
    exact ⟨gap.1, gap.2.2.2, gap.2.1, gap.2.2.1,
      fun both => none ((branchIntersection gap).mpr both)⟩
  · rintro ⟨b, no, cg, ch, apart⟩
    have gap : AtBranch D (Joined ids C) f g h := ⟨b, cg, ch, no⟩
    exact ⟨gap, fun someGap => apart ((branchIntersection gap).mp someGap)⟩

/- Two colors 10 and 01, in either order, above a missing parent 00.
   The equivalence concerns only this decomposition of f. -/
theorem twoColors (P Q : F → Prop) :
    (AtBranch D (fun x => P x ∨ Q x) f g h ∧
      ¬ AtBranch D P f g h ∧ ¬ AtBranch D Q f g h) ↔
    (D.branch f g h ∧ ¬ P f ∧ ¬ Q f ∧
      ((P g ∧ ¬ Q g ∧ ¬ P h ∧ Q h) ∨ (¬ P g ∧ Q g ∧ P h ∧ ¬ Q h))) := by
  constructor
  · rintro ⟨⟨b, cg, ch, no⟩, left, right⟩
    have np : ¬ P f := fun p => no (Or.inl p)
    have nq : ¬ Q f := fun q => no (Or.inr q)
    have lp : P g → P h → False := fun x y => left ⟨b, x, y, np⟩
    have rq : Q g → Q h → False := fun x y => right ⟨b, x, y, nq⟩
    refine ⟨b, np, nq, ?_⟩
    rcases cg with p | q
    · have y := ch.resolve_left (lp p)
      exact Or.inl ⟨p, fun x => rq x y, lp p, y⟩
    · have y := ch.resolve_right (rq q)
      exact Or.inr ⟨fun x => lp x y, q, y, rq q⟩
  · rintro ⟨b, np, nq, colors⟩
    have no : ¬ (P f ∨ Q f) := fun pf => pf.elim np nq
    rcases colors with ⟨pg, ng, nh, qh⟩ | ⟨ng, qg, ph, nh⟩
    · exact ⟨⟨b, Or.inl pg, Or.inr qh, no⟩, fun a => nh a.2.2.1, fun a => ng a.2.1⟩
    · exact ⟨⟨b, Or.inr qg, Or.inl ph, no⟩, fun a => ng a.2.1, fun a => nh a.2.2.1⟩

/- At a vertex the same parent may have a different witnessing branch.
   A missing true base is also a witness whenever a participant exists. -/
theorem vertexWitness (active : ids ≠ []) (gap : AtVertex D (Joined ids C) f) :
    (∃ i ∈ ids, AtVertex D (C i) f) ↔
    (D.valid f ∧ D.base f) ∨
      ∃ g h, D.branch f g h ∧ ∃ i ∈ ids, C i g ∧ C i h := by
  have no : ¬ Joined ids C f := by
    rcases gap with a | ⟨_, _, a⟩
    · exact a.2.2
    · exact a.2.2.2
  constructor
  · rintro ⟨i, hi, a | ⟨x, y, a⟩⟩
    · exact Or.inl ⟨a.1, a.2.1⟩
    · exact Or.inr ⟨x, y, a.1, i, hi, a.2.1, a.2.2.1⟩
  · rintro (⟨truth, base⟩ | ⟨x, y, b, i, hi, cx, cy⟩)
    · cases ids with
      | nil => exact False.elim (active rfl)
      | cons i tail =>
        have hi : i ∈ i :: tail := List.mem_cons_self
        exact ⟨i, hi, Or.inl ⟨truth, base, fun cf => no ⟨i, hi, cf⟩⟩⟩
    · exact ⟨i, hi, Or.inr ⟨x, y, b, cx, cy, fun cf => no ⟨i, hi, cf⟩⟩⟩

theorem joinedSound (sound : Sound D ids C) : ∀ x, Joined ids C x → D.valid x := by
  rintro x ⟨i, hi, cx⟩
  exact sound i hi x cx

/- Comparability is only assumed at true parents. Soundness and the
   reverse truth implication of Legal are used before invoking it. -/
theorem comparableBranch (law : Legal D) (sound : Sound D ids C)
    (chain : Comparable D ids C) (gap : AtBranch D (Joined ids C) f g h) :
    ∃ i ∈ ids, AtBranch D (C i) f g h := by
  have truth := (law f g h gap.1).2.2.2.2.mpr
    ⟨joinedSound sound g gap.2.1, joinedSound sound h gap.2.2.1⟩
  apply (branchIntersection gap).mpr
  rcases chain f g h truth gap.1 with le | ge
  · obtain ⟨i, hi, cg⟩ := gap.2.1
    exact ⟨i, hi, cg, le i hi cg⟩
  · obtain ⟨i, hi, ch⟩ := gap.2.2.1
    exact ⟨i, hi, ge i hi ch, ch⟩

theorem comparableVertex (active : ids ≠ []) (law : Legal D) (sound : Sound D ids C)
    (chain : Comparable D ids C) (gap : AtVertex D (Joined ids C) f) :
    ∃ i ∈ ids, AtVertex D (C i) f := by
  rcases gap with a | ⟨x, y, a⟩
  · cases ids with
    | nil => exact False.elim (active rfl)
    | cons i tail =>
      have hi : i ∈ i :: tail := List.mem_cons_self
      exact ⟨i, hi, Or.inl (allAtBase a i hi)⟩
  · obtain ⟨i, hi, localGap⟩ := comparableBranch law sound chain a
    exact ⟨i, hi, Or.inr ⟨x, y, localGap⟩⟩

/- At a fixed bit length, all participants miss the same true formula.
   Descent runs separately for each system; no chain condition is needed. -/
theorem sameLength (law : Legal D) (full : TotalOnTruth D) (sound : Sound D ids C)
    (gap : Defect D (Joined ids C) n) :
    (∃ x, D.bits x = n ∧ D.valid x ∧ ∀ i ∈ ids, ¬ C i x) ∧
      ∀ i ∈ ids, Defect D (C i) n := by
  obtain ⟨x, len, truth, no⟩ := LocalOmission.reflect D _ law (joinedSound sound) n gap
  have misses : ∀ i ∈ ids, ¬ C i x := fun i hi cx => no ⟨i, hi, cx⟩
  refine ⟨⟨x, len, truth, misses⟩, ?_⟩
  intro i hi
  exact descend D (C i) law full n ⟨x, len, truth, misses i hi⟩

/- With no outgoing edge, coverage forces any missing true vertex to
   be a base. This excludes a height-zero counterexample. -/
theorem terminalCommon (full : TotalOnTruth D) (truth : D.valid f)
    (terminal : ∀ x y, ¬ D.branch f x y) (P Q : F → Prop) (p : ¬ P f) (q : ¬ Q f) :
    AtVertex D P f ∧ AtVertex D Q f := by
  have base : D.base f := by
    apply Classical.byContradiction
    intro no
    obtain ⟨x, y, b⟩ := full f truth no
    exact terminal x y b
  exact ⟨Or.inl ⟨truth, base, p⟩, Or.inl ⟨truth, base, q⟩⟩

/- Three equal-length true nodes. d is the sole parent, with leaves a and b.
   The abstract bit length does not implement a formula encoding. -/
open LocalOmission.Node

def twoLeaf : Frame Node where
  bits := fun _ => 2
  rank := fun x => match x with | d => 1 | _ => 0
  valid := fun _ => True
  base := fun x => x = a ∨ x = b
  branch := fun f g h => f = d ∧ g = a ∧ h = b

def leaf (i : Bool) : Node := if i then b else a

def label (i : Bool) (x : Node) : Prop := x = leaf i

def accepts (i : Bool) (x : Node) (p : List Bool) : Prop := label i x ∧ p = []

theorem emptyProof (q : Nat → Nat) (i : Bool) (x : Node) :
    Short twoLeaf (accepts i) q x ↔ label i x := by
  constructor
  · rintro ⟨_, _, ok⟩
    exact ok.1
  · exact fun hx => ⟨[], Nat.zero_le _, hx, rfl⟩

theorem heightOne :
    Legal twoLeaf ∧ TotalOnTruth twoLeaf ∧
    (∀ i x p, accepts i x p → twoLeaf.valid x) ∧
    twoLeaf.branch d a b ∧
    (∀ f g h, twoLeaf.branch f g h →
      twoLeaf.rank f = 1 ∧ twoLeaf.rank g = 0 ∧ twoLeaf.rank h = 0 ∧
      twoLeaf.base g ∧ twoLeaf.base h) := by
  refine ⟨?_, ?_, fun _ _ _ _ => trivial, ⟨rfl, rfl, rfl⟩, ?_⟩
  · rintro _ _ _ ⟨rfl, rfl, rfl⟩
    exact ⟨rfl, rfl, Nat.zero_lt_one, Nat.zero_lt_one, iff_of_true trivial ⟨trivial, trivial⟩⟩
  · intro x _ notBase
    cases x with
    | a => exact False.elim (notBase (Or.inl rfl))
    | b => exact False.elim (notBase (Or.inr rfl))
    | d => exact ⟨a, b, rfl, rfl, rfl⟩
  · rintro _ _ _ ⟨rfl, rfl, rfl⟩
    exact ⟨rfl, rfl, rfl, Or.inl rfl, Or.inr rfl⟩

theorem oppositeLeaf (i : Bool) (x : Node) :
    AtVertex twoLeaf (label i) x ↔ x = leaf (!i) := by
  cases i <;> cases x <;>
    simp [AtVertex, AtBase, AtBranch, twoLeaf, label, leaf, and_assoc]

theorem noCommonVertex :
    twoLeaf.valid d ∧ ¬ Joined [false, true] label d ∧
    AtBranch twoLeaf (Joined [false, true] label) d a b ∧
    (∀ i ∈ [false, true], Defect twoLeaf (label i) 2) ∧
    ¬ ∃ x, AtVertex twoLeaf (label false) x ∧ AtVertex twoLeaf (label true) x := by
  have no : ¬ Joined [false, true] label d := by
    rintro ⟨i, _, ok⟩
    cases i <;> cases ok
  have both : AtBranch twoLeaf (Joined [false, true] label) d a b :=
    ⟨⟨rfl, rfl, rfl⟩, ⟨false, by simp, rfl⟩, ⟨true, by simp, rfl⟩, no⟩
  have gap : Defect twoLeaf (Joined [false, true] label) 2 :=
    (defectAtLength _ _ _).mpr ⟨d, rfl, Or.inr ⟨a, b, both⟩⟩
  have sound : Sound twoLeaf [false, true] label := fun _ _ _ _ => trivial
  refine ⟨trivial, no, both, (sameLength heightOne.1 heightOne.2.1 sound gap).2, ?_⟩
  rintro ⟨x, hx, hy⟩
  have eq := ((oppositeLeaf false x).mp hx).symm.trans ((oppositeLeaf true x).mp hy)
  cases eq

end UnionOmission
