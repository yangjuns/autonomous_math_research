/- Append to LocalOmission.lean. C and N are predicates of existence of
   admissible positive and negative certificates. No running time is asserted. -/
set_option autoImplicit false
namespace PromiseOmission
open LocalOmission

variable {F : Type} (D : Frame F) (C N : F → Prop)

/- L, W and D in the audit. The existing Defect records existence at length n. -/
def Eligible (f : F) : Prop :=
  (D.valid f ∧ D.base f) ∨ ∃ g h, D.branch f g h ∧ C g ∧ C h

def Reported (n : Nat) : Prop :=
  ∃ f, D.bits f = n ∧ Eligible D C f ∧ N f

theorem defectAt (n : Nat) :
    Defect D C n ↔ ∃ f, D.bits f = n ∧ Eligible D C f ∧ ¬ C f := by
  constructor
  · rintro (⟨f, len, v, b, no⟩ | ⟨f, g, h, len, br, cg, ch, no⟩)
    · exact ⟨f, len, Or.inl ⟨v, b⟩, no⟩
    · exact ⟨f, len, Or.inr ⟨g, h, br, cg, ch⟩, no⟩
  · rintro ⟨f, len, (⟨v, b⟩ | ⟨g, h, br, cg, ch⟩), no⟩
    · exact Or.inl ⟨f, len, v, b, no⟩
    · exact Or.inr ⟨f, g, h, len, br, cg, ch, no⟩

/- 33. Confirm the promise domain before using any negative evidence. -/
theorem eligibleTruth (law : Legal D) (sound : ∀ f, C f → D.valid f)
    (f : F) (eligible : Eligible D C f) : D.valid f := by
  rcases eligible with ⟨v, _⟩ | ⟨g, h, br, cg, ch⟩
  · exact v
  · obtain ⟨_, _, _, _, truth⟩ := law f g h br
    exact truth.mpr ⟨sound g cg, sound h ch⟩

theorem truthPromise (law : Legal D) (sound : ∀ f, C f → D.valid f)
    (promise : ∀ f, D.valid f → (¬ C f ↔ N f)) (f : F) :
    (Eligible D C f ∧ ¬ C f) ↔ (Eligible D C f ∧ N f) := by
  have ok := fun e => promise f (eligibleTruth D C law sound f e)
  exact ⟨fun ⟨e, no⟩ => ⟨e, (ok e).mp no⟩, fun ⟨e, neg⟩ => ⟨e, (ok e).mpr neg⟩⟩

theorem shortWitnesses (law : Legal D) (R W : F → List Bool → Prop)
    (q p : Nat → Nat) (sound : ∀ f z, R f z → D.valid f)
    (promise : ∀ f, D.valid f → (¬ Short D R q f ↔ Short D W p f)) (n : Nat) :
    Defect D (Short D R q) n ↔ Reported D (Short D R q) (Short D W p) n := by
  have reliable : ∀ f, Short D R q f → D.valid f := by
    rintro f ⟨z, _, checked⟩
    exact sound f z checked
  have point := truthPromise D _ _ law reliable promise
  exact (defectAt D (Short D R q) n).trans
    ⟨fun ⟨f, len, d⟩ => ⟨f, len, (point f).mp d⟩,
     fun ⟨f, len, w⟩ => ⟨f, len, (point f).mpr w⟩⟩

/- 34. One child places the true parent in the promise domain.
   Both children still have to be checked for this particular branch. -/
def OneChildPromise : Prop :=
  ∀ f, D.valid f → (∃ g h, D.branch f g h ∧ (C g ∨ C h)) → (¬ C f ↔ N f)

theorem oneChild (law : Legal D) (sound : ∀ f, C f → D.valid f)
    (promise : OneChildPromise D C N) (f g h : F) (br : D.branch f g h) :
    (C g ∧ C h ∧ ¬ C f) ↔ (C g ∧ C h ∧ N f) := by
  have ok (cg : C g) (ch : C h) : ¬ C f ↔ N f :=
    promise f (eligibleTruth D C law sound f (Or.inr ⟨g, h, br, cg, ch⟩))
      ⟨g, h, br, Or.inl cg⟩
  exact ⟨fun ⟨cg, ch, no⟩ => ⟨cg, ch, (ok cg ch).mp no⟩,
         fun ⟨cg, ch, neg⟩ => ⟨cg, ch, (ok cg ch).mpr neg⟩⟩

/- 36. C and N may overlap. All tests below refer to the same fixed length. -/
def ExactAt (n : Nat) : Prop :=
  ∀ f, D.bits f = n → (C f ↔ D.valid f)

def DisjointAt (n : Nat) : Prop :=
  ¬ ∃ f, D.bits f = n ∧ C f ∧ N f

theorem pointwiseCriterion (n : Nat) :
    (∀ f, D.bits f = n → Eligible D C f → N f → ¬ C f) ↔
    ¬ ∃ f, D.bits f = n ∧ Eligible D C f ∧ C f ∧ N f := by
  constructor
  · rintro ok ⟨f, len, e, cf, neg⟩
    exact ok f len e neg cf
  · exact fun none f len e neg cf => none ⟨f, len, e, cf, neg⟩

theorem noDefect (law : Legal D) (full : TotalOnTruth D)
    (sound : ∀ f, C f → D.valid f) (n : Nat) :
    ¬ Defect D C n ↔ ExactAt D C n := by
  constructor
  · intro none f len
    refine ⟨sound f, fun v => Classical.byContradiction fun no => ?_⟩
    exact none (descend D C law full n ⟨f, len, v, no⟩)
  · intro all gap
    obtain ⟨f, len, v, no⟩ := reflect D C law sound n gap
    exact no ((all f len).mpr v)

theorem eligibleWhenExact (law : Legal D) (full : TotalOnTruth D)
    (n : Nat) (all : ExactAt D C n) (f : F) (len : D.bits f = n) (v : D.valid f) :
    Eligible D C f := by
  by_cases b : D.base f
  · exact Or.inl ⟨v, b⟩
  obtain ⟨g, h, br⟩ := full f v b
  obtain ⟨lg, lh, _, _, truth⟩ := law f g h br
  obtain ⟨vg, vh⟩ := truth.mp v
  exact Or.inr ⟨g, h, br, (all g (lg.trans len)).mpr vg, (all h (lh.trans len)).mpr vh⟩

theorem lengthCriterion (law : Legal D) (full : TotalOnTruth D)
    (sound : ∀ f, C f → D.valid f) (n : Nat) :
    (Reported D C N n → Defect D C n) ↔ (ExactAt D C n → DisjointAt D C N n) := by
  have empty := noDefect D C law full sound n
  constructor
  · rintro ok all ⟨f, len, cf, neg⟩
    have e := eligibleWhenExact D C law full n all f len (sound f cf)
    exact (empty.mpr all) (ok ⟨f, len, e, neg⟩)
  · rintro disjoint ⟨f, len, e, neg⟩
    apply Classical.byContradiction
    intro none
    have all := empty.mp none
    exact disjoint all ⟨f, len, (all f len).mpr (eligibleTruth D C law sound f e), neg⟩

theorem existenceCriterion (law : Legal D) (full : TotalOnTruth D)
    (sound : ∀ f, C f → D.valid f) (n : Nat) :
    (Defect D C n ↔ Reported D C N n) ↔
    ((ExactAt D C n → DisjointAt D C N n) ∧ (Defect D C n → Reported D C N n)) := by
  have criterion := lengthCriterion D C N law full sound n
  exact ⟨fun both => ⟨criterion.mp both.mpr, both.mp⟩,
         fun ⟨safe, complete⟩ => ⟨complete, criterion.mpr safe⟩⟩

/- 35. An abstract table at one common length. The two ordered pairs
   at lower are distinct. Only upper has a unique decomposition. -/
def UniqueSplit (f : F) : Prop :=
  ∃ g h, D.branch f g h ∧ ∀ u v, D.branch f u v → u = g ∧ v = h

inductive Six where
  | lower | upper | a1 | a2 | a3 | a4
open Six

def table (n : Nat) : Frame Six where
  bits := fun _ => n
  rank := fun x => match x with | lower => 1 | upper => 2 | _ => 0
  valid := fun _ => True
  base := fun x => match x with | lower | upper => False | _ => True
  branch := fun x y z =>
    (x = lower ∧ ((y = a1 ∧ z = a2) ∨ (y = a3 ∧ z = a4))) ∨
    (x = upper ∧ y = lower ∧ z = a1)

theorem uniqueOmission (n : Nat) :
    Legal (table n) ∧ TotalOnTruth (table n) ∧
    (∀ x, (table n).base x → (table n).valid x) ∧
    (∀ x, UniqueSplit (table n) x ↔ x = upper) ∧
    (∀ x, (table n).valid x → UniqueSplit (table n) x → (¬ (table n).base x ↔ x = upper)) ∧
    Defect (table n) (table n).base n ∧
    ¬ Reported (table n) (table n).base (fun x => x = upper) n := by
  have only : ∀ x, UniqueSplit (table n) x ↔ x = upper := by
    intro x
    constructor
    · rintro ⟨g, h, (⟨rfl, _⟩ | ⟨eq, _⟩), uniq⟩
      · have first := (uniq a1 a2 (Or.inl ⟨rfl, Or.inl ⟨rfl, rfl⟩⟩)).1
        have second := (uniq a3 a4 (Or.inl ⟨rfl, Or.inr ⟨rfl, rfl⟩⟩)).1
        cases first.trans second.symm
      · exact eq
    · rintro rfl
      refine ⟨lower, a1, Or.inr ⟨rfl, rfl, rfl⟩, ?_⟩
      rintro u v (⟨eq, _⟩ | ⟨_, pair⟩)
      · cases eq
      · exact pair
  refine ⟨?_, ?_, fun _ _ => trivial, only, ?_, ?_, ?_⟩
  · rintro x y z (⟨rfl, (⟨rfl, rfl⟩ | ⟨rfl, rfl⟩)⟩ | ⟨rfl, rfl, rfl⟩)
    · exact ⟨rfl, rfl, Nat.zero_lt_one, Nat.zero_lt_one, iff_of_true trivial ⟨trivial, trivial⟩⟩
    · exact ⟨rfl, rfl, Nat.zero_lt_one, Nat.zero_lt_one, iff_of_true trivial ⟨trivial, trivial⟩⟩
    · exact ⟨rfl, rfl, Nat.lt_succ_self 1, Nat.zero_lt_succ 1, iff_of_true trivial ⟨trivial, trivial⟩⟩
  · intro x _ nonbase
    cases x
    · exact ⟨a1, a2, Or.inl ⟨rfl, Or.inl ⟨rfl, rfl⟩⟩⟩
    · exact ⟨lower, a1, Or.inr ⟨rfl, rfl, rfl⟩⟩
    all_goals exact (nonbase trivial).elim
  · intro x _ uniq
    obtain rfl := (only x).mp uniq
    exact iff_of_true (fun h => h) rfl
  · exact Or.inr ⟨lower, a1, a2, rfl, Or.inl ⟨rfl, Or.inl ⟨rfl, rfl⟩⟩,
      trivial, trivial, fun h => h⟩
  · rintro ⟨x, _, (⟨_, b⟩ | ⟨g, h, br, cg, _⟩), rfl⟩
    · exact b
    · rcases br with ⟨eq, _⟩ | ⟨_, rfl, _⟩
      · cases eq
      · exact cg

end PromiseOmission
