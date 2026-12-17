import Std

namespace Matching

def row : Fin 12 → Fin 4
  | 0 => 0
  | 1 => 0
  | 2 => 0
  | 3 => 1
  | 4 => 1
  | 5 => 1
  | 6 => 2
  | 7 => 2
  | 8 => 2
  | 9 => 3
  | 10 => 3
  | 11 => 3

def rows : Fin 4 → Fin 12 × Fin 12 × Fin 12
  | 0 => (0, 1, 2)
  | 1 => (3, 4, 5)
  | 2 => (6, 7, 8)
  | 3 => (9, 10, 11)

def col : Fin 12 → Fin 4
  | 0 => 1
  | 1 => 2
  | 2 => 3
  | 3 => 0
  | 4 => 2
  | 5 => 3
  | 6 => 0
  | 7 => 1
  | 8 => 3
  | 9 => 0
  | 10 => 1
  | 11 => 2

def cols : Fin 4 → Fin 12 × Fin 12 × Fin 12
  | 0 => (3, 6, 9)
  | 1 => (0, 7, 10)
  | 2 => (1, 4, 11)
  | 3 => (2, 5, 8)

def sym : Fin 12 → Fin 4
  | 0 => 1
  | 1 => 2
  | 2 => 3
  | 3 => 2
  | 4 => 3
  | 5 => 0
  | 6 => 3
  | 7 => 0
  | 8 => 1
  | 9 => 1
  | 10 => 2
  | 11 => 0

def syms : Fin 4 → Fin 12 × Fin 12 × Fin 12
  | 0 => (5, 7, 11)
  | 1 => (0, 8, 9)
  | 2 => (1, 3, 10)
  | 3 => (2, 4, 6)

def weight (w : Fin 12 → Int) (t : Fin 12 × Fin 12 × Fin 12) :=
  w t.1 + w t.2.1 + w t.2.2

def Star {E : Type} (pred : E → Prop) (a b c : E) : Prop :=
  a ≠ b ∧ a ≠ c ∧ b ≠ c ∧ ∀ e, pred e ↔ e = a ∨ e = b ∨ e = c

theorem row_star (v : Fin 4) :
    Star (fun e => row e = v) (rows v).1 (rows v).2.1 (rows v).2.2 := by
  unfold Star
  revert v
  decide

theorem col_star (v : Fin 4) :
    Star (fun e => col e = v) (cols v).1 (cols v).2.1 (cols v).2.2 := by
  unfold Star
  revert v
  decide

theorem sym_star (v : Fin 4) :
    Star (fun e => sym e = v) (syms v).1 (syms v).2.1 (syms v).2.2 := by
  unfold Star
  revert v
  decide

theorem base_linear : ∀ e f : Fin 12,
    ((row e = row f ∧ col e = col f) ∨ (row e = row f ∧ sym e = sym f) ∨
      (col e = col f ∧ sym e = sym f)) → e = f := by
  decide

structure Cycle (I : Type) where
  next : I → I
  prev : I → I
  left : ∀ i, prev (next i) = i
  right : ∀ i, next (prev i) = i
  orbit : ∀ f : I → Bool, (∀ i, f i = f (next i)) → ∀ i j, f i = f j

def ring (n : Nat) : Cycle (Fin (n+1)) where
  next i := ⟨if i.val = n then 0 else i.val + 1, by split <;> omega⟩
  prev i := ⟨if i.val = 0 then n else i.val - 1, by split <;> omega⟩
  left i := by
    apply Fin.ext
    dsimp
    all_goals (repeat first | split | omega)
  right i := by
    apply Fin.ext
    dsimp
    all_goals (repeat first | split | omega)
  orbit f h := by
    have const (i : Fin (n+1)) : f i = f 0 := by
      induction i using Fin.induction with
      | zero => rfl
      | succ j ih =>
        have step := h j.castSucc
        have ne : j.castSucc.val ≠ n := by change j.val ≠ n; omega
        simp only [ne, if_false] at step
        exact step.symm.trans ih
    exact fun i j => (const i).trans (const j).symm

variable {I : Type} (s : Cycle I)

abbrev Edge (I : Type) := I × Fin 12
abbrev Point (I : Type) := I × Fin 4

def R (e : Edge I) : Point I := (e.1, row e.2)
def C (e : Edge I) : Point I := (e.1, col e.2)
def S (e : Edge I) : Point I :=
  (if e.2 = 9 then s.next e.1 else e.1, sym e.2)

def fromSym (i : I) (e : Fin 12) : Edge I :=
  (if e = 9 then s.prev i else i, e)

theorem linear (e f : Edge I) :
    ((R e = R f ∧ C e = C f) ∨ (R e = R f ∧ S s e = S s f) ∨
     (C e = C f ∧ S s e = S s f)) → e = f := by
  simp only [R, C, S, Prod.mk.injEq]
  intro h
  apply Prod.ext
  · exact h.elim (fun a => a.1.1) (fun a => a.elim (fun b => b.1.1) (fun b => b.1.1))
  · apply base_linear
    rcases h with a | a | a
    · exact .inl ⟨a.1.2, a.2.2⟩
    · exact .inr (.inl ⟨a.1.2, a.2.2⟩)
    · exact .inr (.inr ⟨a.1.2, a.2.2⟩)

private theorem lift_star (g : Fin 12 → Fin 4) (G : Edge I → Point I)
    (u : I → Fin 12 → Edge I)
    (inv : ∀ i e, (u i e).2 = e)
    (fib : ∀ i v e, G e = (i,v) ↔ g e.2 = v ∧ e = u i e.2)
    (i : I) (v : Fin 4) (a b c : Fin 12) (h : Star (fun e => g e = v) a b c) :
    Star (fun e => G e = (i,v)) (u i a) (u i b) (u i c) := by
  have inj : ∀ x y, u i x = u i y → x = y := by
    intro x y eq
    simpa only [inv] using congrArg Prod.snd eq
  obtain ⟨ha,hb,hc,all⟩ := h
  refine ⟨fun eq => ha (inj _ _ eq), fun eq => hb (inj _ _ eq),
    fun eq => hc (inj _ _ eq), ?_⟩
  intro e
  dsimp only at all ⊢
  rw [fib, all]
  constructor
  · rintro ⟨h',he⟩
    rcases h' with a | b | c
    · exact .inl (he.trans (congrArg (u i) a))
    · exact .inr (.inl (he.trans (congrArg (u i) b)))
    · exact .inr (.inr (he.trans (congrArg (u i) c)))
  · rintro (rfl|rfl|rfl) <;> simp [inv]

theorem regular (i : I) (v : Fin 4) :
    Star (fun e => R e = (i,v)) (i,(rows v).1) (i,(rows v).2.1) (i,(rows v).2.2) ∧
    Star (fun e => C e = (i,v)) (i,(cols v).1) (i,(cols v).2.1) (i,(cols v).2.2) ∧
    Star (fun e => S s e = (i,v)) (fromSym s i (syms v).1)
      (fromSym s i (syms v).2.1) (fromSym s i (syms v).2.2) := by
  refine ⟨lift_star row R Prod.mk (by intros; rfl) ?_ i v _ _ _ (row_star v),
    lift_star col C Prod.mk (by intros; rfl) ?_ i v _ _ _ (col_star v),
    lift_star sym (S s) (fromSym s) (by intros; rfl) ?_ i v _ _ _ (sym_star v)⟩
  · rintro j k ⟨l,e⟩
    simp [R, and_comm]
  · rintro j k ⟨l,e⟩
    simp [C, and_comm]
  · rintro j k ⟨l,e⟩
    by_cases h : e = 9
    · simp only [S, fromSym, h, if_true, Prod.mk.injEq, and_true]
      constructor
      · rintro ⟨rfl,he⟩
        exact ⟨he,(s.left l).symm⟩
      · rintro ⟨he,rfl⟩
        exact ⟨s.right j,he⟩
    · simp [S, fromSym, h, and_comm]

private theorem cases4 (v : Fin 4) : v = 0 ∨ v = 1 ∨ v = 2 ∨ v = 3 := by
  revert v
  decide

theorem connected (r c t : Point I → Bool)
    (h : ∀ e, r (R e) = c (C e) ∧ r (R e) = t (S s e)) (i j : I) (v : Fin 4) :
    r (i,v) = r (j,0) ∧ c (i,v) = r (j,0) ∧ t (i,v) = r (j,0) := by
  have local_eq (l : I) (x : Fin 4) :
      r (l,x) = r (l,0) ∧ c (l,x) = r (l,0) ∧ t (l,x) = r (l,0) := by
    have h0 : r (l,0) = c (l,1) ∧ r (l,0) = t (l,1) := h (l,0)
    have h1 : r (l,0) = c (l,2) ∧ r (l,0) = t (l,2) := h (l,1)
    have h2 : r (l,0) = c (l,3) ∧ r (l,0) = t (l,3) := h (l,2)
    have h3 : r (l,1) = c (l,0) := (h (l,3)).1
    have h5 : r (l,1) = c (l,3) ∧ r (l,1) = t (l,0) := h (l,5)
    have h7 : r (l,2) = c (l,1) := (h (l,7)).1
    have h10 : r (l,3) = c (l,1) := (h (l,10)).1
    have a := h5.1.trans h2.1.symm
    rcases cases4 x with rfl|rfl|rfl|rfl
    · exact ⟨rfl,h3.symm.trans a,h5.2.symm.trans a⟩
    · exact ⟨a,h0.1.symm,h0.2.symm⟩
    · exact ⟨h7.trans h0.1.symm,h1.1.symm,h1.2.symm⟩
    · exact ⟨h10.trans h0.1.symm,h2.1.symm,h2.2.symm⟩
  have step (l : I) : r (l,0) = r (s.next l,0) := by
    have b : r (l,3) = t (s.next l,1) := (h (l,9)).2
    exact (local_eq l 3).1.symm.trans (b.trans (local_eq (s.next l) 1).2.2)
  rw [← s.orbit (fun l => r (l,0)) step i j]
  exact local_eq i v

def block (w : Edge I → Int) (i : I) (e : Fin 12) := w (i,e)

def Loads (w : Edge I → Int) (p : Int → Prop) : Prop :=
  ∀ i, (∀ v, p (weight (block w i) (rows v))) ∧
       (∀ v, p (weight (block w i) (cols v))) ∧
       (∀ v, p (weight (fun e => w (fromSym s i e)) (syms v)))

def Packing (w : Edge I → Int) :=
  (∀ e, 0 ≤ w e) ∧ Loads s w (fun a => a ≤ 1)

def signed (e : Fin 12) : Int :=
  if e = 2 ∨ e = 3 ∨ e = 7 then -1
  else if e = 5 ∨ e = 6 then 2
  else if e = 0 ∨ e = 1 ∨ e = 10 then 1 else 0

theorem signed_range : ∀ e : Fin 12,
    signed e = -1 ∨ signed e = 0 ∨ signed e = 1 ∨ signed e = 2 := by
  decide

theorem certificates :
    ((∀ e : Edge I, (0 : Int) < (fun _ => (1 : Int)) e) ∧
      Loads s (fun _ => 1) (fun a => a = 3)) ∧
    Loads s (fun e => signed e.2) (fun a => a = 1) := by
  constructor
  · refine ⟨fun _ => (by decide : (0 : Int) < 1), fun _ => ?_⟩
    exact ⟨fun _ => rfl, fun _ => rfl, fun _ => rfl⟩
  · intro i
    change (∀ v, weight signed (rows v) = 1) ∧ (∀ v, weight signed (cols v) = 1) ∧
      (∀ v, weight signed (syms v) = 1)
    decide


def total (w : Fin 12 → Int) := w 0 + w 1 + w 2 + w 3 + w 4 + w 5 + w 6 + w 7 + w 8 + w 9 + w 10 + w 11
theorem partial_bound (w : Fin 12 → Int) (hw : ∀ e, 0 ≤ w e)
    (hr : ∀ v, weight w (rows v) ≤ 1)
    (hc : ∀ v, weight w (cols v) ≤ 1)
    (hs : ∀ v, if v = (1 : Fin 4) then w 0 + w 8 ≤ 1 else weight w (syms v) ≤ 1) :
    total w ≤ 3 := by
  have r0 : w 0 + w 1 + w 2 ≤ 1 := hr 0
  have r1 : w 3 + w 4 + w 5 ≤ 1 := hr 1
  have r2 : w 6 + w 7 + w 8 ≤ 1 := hr 2
  have r3 : w 9 + w 10 + w 11 ≤ 1 := hr 3
  unfold total
  apply Int.le_of_not_gt
  intro hn
  have R0 : w 0 + w 1 + w 2 = 1 := by omega
  have R1 : w 3 + w 4 + w 5 = 1 := by omega
  have R2 : w 6 + w 7 + w 8 = 1 := by omega
  have R3 : w 9 + w 10 + w 11 = 1 := by omega
  clear hn r0 r1 r2 r3
  have a0 := hw 0
  have a1 := hw 1
  have a2 := hw 2
  have a3 := hw 3
  have a4 := hw 4
  have a5 := hw 5
  have a6 := hw 6
  have a7 := hw 7
  have a8 := hw 8
  have a9 := hw 9
  have a10 := hw 10
  have a11 := hw 11
  have H : w 0 = 1 ∨ w 1 = 1 ∨ w 2 = 1 := by omega
  have c0 : w 3 + w 6 + w 9 ≤ 1 := hc 0
  have c1 : w 0 + w 7 + w 10 ≤ 1 := hc 1
  have c2 : w 1 + w 4 + w 11 ≤ 1 := hc 2
  have c3 : w 2 + w 5 + w 8 ≤ 1 := hc 3
  have s0 : w 5 + w 7 + w 11 ≤ 1 := by simpa [syms, weight] using hs 0
  have s1 : w 0 + w 8 ≤ 1 := by simpa [syms, weight] using hs 1
  have s2 : w 1 + w 3 + w 10 ≤ 1 := by simpa [syms, weight] using hs 2
  have s3 : w 2 + w 4 + w 6 ≤ 1 := by simpa [syms, weight] using hs 3
  rcases H with h | h | h <;> omega

def three (e : Fin 12) : Int := if e = 0 ∨ e = 3 ∨ e = 11 then 1 else 0

theorem three_spec :
    (∀ e, 0 ≤ three e) ∧ (∀ v, weight three (rows v) ≤ 1) ∧
    (∀ v, weight three (cols v) ≤ 1) ∧ (∀ v, weight three (syms v) ≤ 1) ∧
    three 9 = 0 ∧ total three = 3 := by decide


theorem block_bound (w : Edge I → Int) (h : Packing s w) (i : I) :
    total (block w i) ≤ 3 := by
  apply partial_bound _ (fun e => h.1 (i,e)) (h.2 i).1 (h.2 i).2.1
  intro v
  have hs := (h.2 i).2.2
  rcases cases4 v with rfl|rfl|rfl|rfl
  · exact hs 0
  · change w (i,0) + w (i,8) ≤ 1
    have a : w (i,0) + w (i,8) + w (s.prev i,9) ≤ 1 := hs 1
    have b := h.1 (s.prev i,9)
    omega
  · exact hs 2
  · exact hs 3

theorem no_perfect (i : I) (w : Edge I → Int) (hw : ∀ e, 0 ≤ w e)
    (h : Loads s w (fun a => a = 1)) : False := by
  have le : ∀ a : Int, a = 1 → a ≤ 1 := by intros; omega
  have pack : Packing s w := ⟨hw, fun j =>
    ⟨fun v => le _ ((h j).1 v), fun v => le _ ((h j).2.1 v), fun v => le _ ((h j).2.2 v)⟩⟩
  have b := block_bound s w pack i
  let f := block w i
  have r0 : f 0 + f 1 + f 2 = 1 := (h i).1 0
  have r1 : f 3 + f 4 + f 5 = 1 := (h i).1 1
  have r2 : f 6 + f 7 + f 8 = 1 := (h i).1 2
  have r3 : f 9 + f 10 + f 11 = 1 := (h i).1 3
  change total f ≤ 3 at b
  unfold total at b
  omega

theorem attain : Packing s (fun e => three e.2) := by
  obtain ⟨hw,hr,hc,hs,_⟩ := three_spec
  exact ⟨fun e => hw e.2, fun _ => ⟨hr,hc,hs⟩⟩

def size {m : Nat} (w : Edge (Fin m) → Int) : Int :=
  (List.ofFn fun i => total (block w i)).sum

private theorem sum_bound (m : Nat) (g : Fin m → Int) (h : ∀ i, g i ≤ 3) :
    (List.ofFn g).sum ≤ 3 * (m : Int) := by
  induction m with
  | zero => simp
  | succ m ih =>
    rw [List.ofFn_succ, List.sum_cons]
    have a := h 0
    have b := ih (fun i => g i.succ) (fun i => h i.succ)
    omega

private theorem sum_three (m : Nat) :
    (List.ofFn (fun _ : Fin m => (3 : Int))).sum = 3 * (m : Int) := by
  induction m with
  | zero => simp
  | succ m ih =>
    rw [List.ofFn_succ, List.sum_cons]
    dsimp only
    omega

theorem exact_matching (n : Nat) :
    (∀ w, Packing (ring n) w → size w ≤ 3 * ((n : Int) + 1)) ∧
    (∃ w, Packing (ring n) w ∧ size w = 3 * ((n : Int) + 1)) := by
  constructor
  · intro w h
    exact sum_bound (n+1) (fun i => total (block w i)) (block_bound _ w h)
  · refine ⟨_, attain (ring n), ?_⟩
    change (List.ofFn (fun _ : Fin (n+1) => total three)).sum = _
    rw [three_spec.2.2.2.2.2]
    exact sum_three (n+1)

end Matching
