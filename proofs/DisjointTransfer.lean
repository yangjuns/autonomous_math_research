/- Conditional disjunction argument. P f n denotes the existence of an
   n-symbol proof. No global simulation or effective choice of i is used. -/
set_option autoImplicit false
namespace DisjointTransfer

def Valid {A F : Type} (ev : F → (A → Bool) → Prop) (f : F) : Prop :=
  ∀ x, ev f x

def Separate {A F : Type} {r : Nat} (ev : F → (A → Bool) → Prop)
    (piece : Fin r → F) : Prop :=
  ∃ owner : A → Option (Fin r), ∀ (i : Fin r) (x y : A → Bool),
    (∀ a, owner a = some i → x a = y a) → ev (piece i) x → ev (piece i) y

def Joined {A F : Type} {r : Nat} (ev : F → (A → Bool) → Prop)
    (whole : F) (piece : Fin r → F) : Prop :=
  ∀ x, ev whole x ↔ ∃ i, ev (piece i) x

theorem oneValid {A F : Type} {r : Nat} {ev : F → (A → Bool) → Prop}
    {whole : F} {piece : Fin r → F}
    (sep : Separate ev piece) (join : Joined ev whole piece) (h : Valid ev whole) :
    ∃ i, Valid ev (piece i) := by
  obtain ⟨owner, agree⟩ := sep
  apply Classical.byContradiction
  intro noneValid
  have misses (i : Fin r) : ∃ x, ¬ ev (piece i) x := by
    apply Classical.byContradiction
    intro noMiss
    apply noneValid
    refine ⟨i, ?_⟩
    intro x
    exact Classical.byContradiction fun bad => noMiss ⟨x, bad⟩
  let badAt (i : Fin r) := Classical.choose (misses i)
  let readAt (a : A) (whereAt : Option (Fin r)) : Bool :=
    match whereAt with
    | some i => badAt i a
    | none => false
  let x (a : A) := readAt a (owner a)
  obtain ⟨i, yes⟩ := (join x).mp (h x)
  have same (a : A) (ha : owner a = some i) : x a = badAt i a := by
    exact congrArg (readAt a) ha
  exact (Classical.choose_spec (misses i)) (agree i x (badAt i) same yes)

def cost (d n : Nat) : Nat := (n + 2) ^ d

def Short {F : Type} (P : F → Nat → Prop) (f : F) (n : Nat) : Prop :=
  ∃ u, P f u ∧ u ≤ n

def Bounded {A F : Type} (ev : F → (A → Bool) → Prop) (bits : F → Nat)
    (P : F → Nat → Prop) : Prop :=
  ∃ d, ∀ f, Valid ev f → Short P f (cost d (bits f))

def SimOn {F : Type} {r : Nat} (P Q : F → Nat → Prop) (piece : Fin r → F)
    (c : Nat) : Prop :=
  ∀ i n, P (piece i) n → Short Q (piece i) (cost c n)

/- Output size is used only for the displayed pieces. The budget contains
   no iteration over the number of disjuncts. -/
theorem transfer {A F : Type} {ev : F → (A → Bool) → Prop}
    {bits : F → Nat} {P Q : F → Nat → Prop} {r a c d s : Nat}
    {whole : F} {piece : Fin r → F}
    (sep : Separate ev piece) (join : Joined ev whole piece)
    (truth : Valid ev whole) (size : ∀ i, bits (piece i) ≤ cost a s)
    (sim : SimOn P Q piece c)
    (cheap : ∀ i, Valid ev (piece i) → Short P (piece i) (cost d (bits (piece i)))) :
    ∃ i, Valid ev (piece i) ∧ Short Q (piece i) (cost c (cost d (cost a s))) := by
  obtain ⟨i, hi⟩ := oneValid sep join truth
  obtain ⟨u, hu, bound⟩ := cheap i hi
  obtain ⟨v, hv, measured⟩ := sim i u hu
  have cap : u ≤ cost d (cost a s) :=
    Nat.le_trans bound (Nat.pow_le_pow_left (Nat.add_le_add_right (size i) 2) d)
  exact ⟨i, hi, v, hv, Nat.le_trans measured
    (Nat.pow_le_pow_left (Nat.add_le_add_right cap 2) c)⟩

/- Witnesses may depend on P and d. No witness is supplied by definition. -/
def Gap {A F : Type} (ev : F → (A → Bool) → Prop) (bits : F → Nat)
    (P : F → Nat → Prop) (d : Nat) : Prop :=
  ∃ (Q : F → Nat → Prop) (a c r s : Nat) (whole : F) (piece : Fin r → F),
    (∀ f n, Q f n → Valid ev f) ∧ Q whole s ∧
    Separate ev piece ∧ Joined ev whole piece ∧
    (∀ i, bits (piece i) ≤ cost a s) ∧ SimOn P Q piece c ∧
    (∀ i, ¬ Short Q (piece i) (cost c (cost d (cost a s))))

theorem missing {A F : Type} {ev : F → (A → Bool) → Prop}
    {bits : F → Nat} {P : F → Nat → Prop} {d : Nat}
    (gap : Gap ev bits P d) :
    ∃ f, Valid ev f ∧ ¬ Short P f (cost d (bits f)) := by
  obtain ⟨Q, a, c, r, s, whole, piece, sound, proof, sep, join, size, sim, hard⟩ := gap
  apply Classical.byContradiction
  intro noGap
  have cheap (i : Fin r) (hi : Valid ev (piece i)) :
      Short P (piece i) (cost d (bits (piece i))) := by
    apply Classical.byContradiction
    exact fun no => noGap ⟨piece i, hi, no⟩
  obtain ⟨i, _, short⟩ := transfer (bits := bits) (d := d) sep join (sound whole s proof) size sim cheap
  exact hard i short

theorem sufficient {A F : Type} (ev : F → (A → Bool) → Prop) (bits : F → Nat)
    (family : (F → Nat → Prop) → Prop)
    (gaps : ∀ P, family P → ∀ d, Gap ev bits P d) :
    ∀ P, family P → ¬ Bounded ev bits P := by
  intro P inFamily bounded
  obtain ⟨d, cheap⟩ := bounded
  obtain ⟨f, truth, no⟩ := missing (gaps P inFamily d)
  exact no (cheap f truth)

/- One shared input already invalidates the quantifier exchange. -/
theorem overlap :
    (∀ x : Bool → Bool, ∃ i : Bool, x true = i) ∧
    ¬ (∃ i : Bool, ∀ x : Bool → Bool, x true = i) := by
  constructor
  · exact fun x => ⟨x true, rfl⟩
  · intro witness
    obtain ⟨i, hi⟩ := witness
    have impossible : true = false := (hi (fun _ => true)).trans (hi (fun _ => false)).symm
    cases impossible

end DisjointTransfer
