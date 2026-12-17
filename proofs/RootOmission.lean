import LocalOmission
import UnionOmission

/- The same predicate C labels a vertex on every path to it. K retains
   whole decompositions. A local defect is tested in the original frame. -/
set_option autoImplicit false
namespace RootOmission
open LocalOmission UnionOmission

variable {F : Type}

inductive Reach (K : F → F → F → Prop) (root : F) : F → Prop where
  | here : Reach K root root
  | left {x y z : F} : Reach K root x → K x y z → Reach K root y
  | right {x y z : F} : Reach K root x → K x y z → Reach K root z

def Covers (D : Frame F) (K : F → F → F → Prop) : Prop :=
  ∀ x, D.valid x → ¬ D.base x → ∃ y z, K x y z

def Preserves (K : F → F → F → Prop) (C : F → Prop) : Prop :=
  ∀ x y z, K x y z → C x → C y ∧ C z

def ReachableDefect (D : Frame F) (K : F → F → F → Prop) (C : F → Prop) (root : F) : Prop :=
  ∃ x, Reach K root x ∧ AtVertex D C x

variable {D : Frame F} {K : F → F → F → Prop} {C : F → Prop} {root x : F}

theorem reachableTruth (law : Legal D) (kept : ∀ f g h, K f g h → D.branch f g h)
    (truth : D.valid root) (path : Reach K root x) :
    D.bits x = D.bits root ∧ D.valid x := by
  induction path with
  | here => exact ⟨rfl, truth⟩
  | left _ pair ih =>
    obtain ⟨len, _, _, _, v⟩ := law _ _ _ (kept _ _ _ pair)
    exact ⟨len.trans ih.1, (v.mp ih.2).1⟩
  | right _ pair ih =>
    obtain ⟨_, len, _, _, v⟩ := law _ _ _ (kept _ _ _ pair)
    exact ⟨len.trans ih.1, (v.mp ih.2).2⟩

/- 50–51. Descent needs a whole retained pair at every nonbase true
   vertex. It uses the downward truth implication and no property of C. -/
theorem rootDescent (law : Legal D) (kept : ∀ f g h, K f g h → D.branch f g h)
    (full : Covers D K) (truth : D.valid root) (missing : ¬ C root) :
    ReachableDefect D K C root := by
  suffices ∀ r f, D.rank f = r → Reach K root f → ¬ C f → ReachableDefect D K C root from
    this _ root rfl .here missing
  intro r
  induction r using Nat.strongRecOn with
  | ind r prev =>
    intro f rank path no
    have v := (reachableTruth law kept truth path).2
    by_cases base : D.base f
    · exact ⟨f, path, Or.inl ⟨v, base, no⟩⟩
    obtain ⟨g, h, pair⟩ := full f v base
    have br := kept f g h pair
    obtain ⟨_, _, rg, rh, _⟩ := law f g h br
    by_cases cg : C g
    · by_cases ch : C h
      · exact ⟨f, path, Or.inr ⟨g, h, br, cg, ch, no⟩⟩
      · exact prev _ (rank ▸ rh) h rfl (.right path pair) ch
    · exact prev _ (rank ▸ rg) g rfl (.left path pair) cg

/- The converse only uses preservation on the edges traversed.
   A path of length zero transfers the root label unchanged. -/
theorem along (step : Preserves K C) (path : Reach K root x) (cert : C root) : C x := by
  induction path with
  | here => exact cert
  | left _ pair ih => exact (step _ _ _ pair ih).1
  | right _ pair ih => exact (step _ _ _ pair ih).2

theorem rootMissing (step : Preserves K C) (gap : ReachableDefect D K C root) :
    ¬ C root := by
  obtain ⟨f, path, defect⟩ := gap
  intro cert
  have cf := along step path cert
  rcases defect with ⟨_, _, no⟩ | ⟨_, _, _, _, _, no⟩
  · exact no cf
  · exact no cf

theorem retainedCriterion (law : Legal D) (kept : ∀ f g h, K f g h → D.branch f g h)
    (full : Covers D K) (step : Preserves K C) (truth : D.valid root) :
    ¬ C root ↔ ReachableDefect D K C root :=
  ⟨rootDescent law kept full truth, rootMissing step⟩

theorem allEdges (law : Legal D) (full : TotalOnTruth D)
    (step : Preserves D.branch C) (truth : D.valid root) :
    ¬ C root ↔ ReachableDefect D D.branch C root :=
  retainedCriterion law (fun _ _ _ br => br) full step truth

/- 51. Taking all preserving pairs avoids any algorithmic choice of a pair. -/
def PreservingPair (D : Frame F) (C : F → Prop) (f g h : F) : Prop :=
  D.branch f g h ∧ (C f → C g ∧ C h)

theorem preservingPairs (law : Legal D)
    (available : ∀ f, D.valid f → ¬ D.base f →
      ∃ g h, D.branch f g h ∧ (C f → C g ∧ C h)) (truth : D.valid root) :
    ¬ C root ↔ ReachableDefect D (PreservingPair D C) C root :=
  retainedCriterion law (fun _ _ _ pair => pair.1) available (fun _ _ _ pair => pair.2) truth

/- 49. A five-vertex table at one common length, with a single-bit
   certificate. This is the abstract frame, without a formula encoding. -/
inductive Five where
  | t1 | t2 | t3 | t4 | t5
open Five

def table (n : Nat) : Frame Five where
  bits := fun _ => n
  rank := fun f => match f with | t1 => 2 | t2 => 1 | _ => 0
  valid := fun _ => True
  base := fun f => f ≠ t1 ∧ f ≠ t2
  branch := fun f g h =>
    (f = t1 ∧ g = t2 ∧ h = t3) ∨ (f = t2 ∧ g = t4 ∧ h = t5)

def accept (f : Five) (p : List Bool) : Prop := f ≠ t2 ∧ p = [false]

def certified (n : Nat) : Five → Prop := Short (table n) accept (fun _ => 1)

theorem fiveVertices (n : Nat) :
    Legal (table n) ∧ TotalOnTruth (table n) ∧
    (∀ f p, accept f p → (table n).valid f) ∧
    (∀ f, (∀ g h, ¬ (table n).branch f g h) → certified n f) ∧
    (table n).valid t1 ∧ certified n t1 ∧
    Reach (table n).branch t1 t2 ∧ AtVertex (table n) (certified n) t2 ∧
    ¬ Preserves (table n).branch (certified n) := by
  have yes : ∀ f, f ≠ t2 → certified n f :=
    fun _ ne => ⟨[false], Nat.le_refl 1, ne, rfl⟩
  have no : ¬ certified n t2 := by
    rintro ⟨_, _, ne, _⟩
    exact ne rfl
  have top : (table n).branch t1 t2 t3 := Or.inl ⟨rfl, rfl, rfl⟩
  have below : (table n).branch t2 t4 t5 := Or.inr ⟨rfl, rfl, rfl⟩
  have rootCert := yes t1 (by intro eq; cases eq)
  refine ⟨?_, ?_, fun _ _ _ => trivial, ?_, trivial, rootCert,
    .left .here top, Or.inr ⟨t4, t5, below, ?_, ?_, no⟩, ?_⟩
  · rintro f g h (⟨rfl, rfl, rfl⟩ | ⟨rfl, rfl, rfl⟩)
    · exact ⟨rfl, rfl, Nat.lt_succ_self 1, Nat.zero_lt_succ 1, iff_of_true trivial ⟨trivial, trivial⟩⟩
    · exact ⟨rfl, rfl, Nat.zero_lt_one, Nat.zero_lt_one, iff_of_true trivial ⟨trivial, trivial⟩⟩
  · intro f _ nb
    cases f
    · exact ⟨t2, t3, top⟩
    · exact ⟨t4, t5, below⟩
    all_goals
      apply False.elim
      apply nb
      constructor <;> intro eq <;> cases eq
  · intro f leaf
    apply yes
    rintro rfl
    exact leaf _ _ below
  · exact yes t4 (by intro eq; cases eq)
  · exact yes t5 (by intro eq; cases eq)
  · exact fun step => no (step _ _ _ top rootCert).1

end RootOmission
