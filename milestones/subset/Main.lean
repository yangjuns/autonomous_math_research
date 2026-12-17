import Std

namespace SubsetResidues

def bits : Nat → List Nat
  | 0 => []
  | k + 1 => 2^k :: bits k

def weights (k : Nat) : List Nat :=
  (2*2^k+1) :: (3*2^k+1) :: (4*2^k+1) :: bits k

def target (k : Nat) := 5*2^k+1

def Reach (w : List Nat) (s : Nat) : Prop :=
  ∃ u : List Nat, u.Sublist w ∧ u.sum = s

def Test (w : List Nat) (t : Nat) (ds : List Nat) : Prop :=
  ∃ u : List Nat, u.Sublist w ∧ ∀ d ∈ ds, u.sum % d = t % d

abbrev Pass (k : Nat) (ds : List Nat) := Test (weights k) (target k) ds

def period : List Nat → Nat
  | [] => 1
  | d :: ds => Nat.lcm d (period ds)

theorem insert (w : List Nat) (a s : Nat) :
    Reach (a :: w) s ↔ Reach w s ∨ (a ≤ s ∧ Reach w (s-a)) := by
  constructor
  · rintro ⟨u, hu, rfl⟩
    rcases List.sublist_cons_iff.mp hu with h | ⟨v, rfl, hv⟩
    · exact Or.inl ⟨u,h,rfl⟩
    · right
      rw [List.sum_cons]
      exact ⟨by omega, v, hv, by omega⟩
  · rintro (⟨u, hu, rfl⟩ | ⟨h, u, hu, hs⟩)
    · exact ⟨u, hu.cons a, rfl⟩
    · exact ⟨a :: u, hu.cons₂ a, by rw [List.sum_cons]; omega⟩

theorem binary (k s : Nat) : Reach (bits k) s ↔ s < 2^k := by
  induction k generalizing s with
  | zero => simp [Reach, bits, List.sublist_nil]; omega
  | succ k ih =>
    rw [bits, insert, ih, ih, Nat.pow_succ]
    omega

theorem bits_data (k : Nat) : (bits k).length = k ∧ (bits k).sum + 1 = 2^k ∧
    (bits k).Nodup ∧ (∀ a ∈ bits k, 0 < a ∧ a < 2^k) := by
  induction k with
  | zero => simp [bits]
  | succ k ih =>
    obtain ⟨hl,hs,hn,ha⟩ := ih
    have h : 0 < 2^k := Nat.pow_pos (by decide)
    rw [bits, List.length_cons, List.sum_cons, List.nodup_cons, Nat.pow_succ]
    refine ⟨by omega, by omega, ⟨fun hx => (Nat.lt_irrefl _) (ha _ hx).2,hn⟩, ?_⟩
    intro a hm
    rcases List.mem_cons.mp hm with rfl | hm
    · omega
    · have := ha a hm
      omega

theorem data (k : Nat) : (weights k).length = k+3 ∧ (weights k).sum = 2*target k ∧
    (weights k).Nodup ∧ (∀ a ∈ weights k, 0 < a ∧ a < target k) := by
  have hp : 0 < 2^k := Nat.pow_pos (by decide)
  obtain ⟨hl,hs,hn,ha⟩ := bits_data k
  have big : ∀ a, 2^k ≤ a → a ∉ bits k := by
    intro a le hm
    have := ha a hm
    omega
  simp only [weights, target, List.length_cons, List.sum_cons, List.nodup_cons, List.mem_cons]
  refine ⟨by omega, by omega, ⟨?_, ?_, big _ (by omega), hn⟩, ?_⟩
  · have h2 := big (2*2^k+1) (by omega)
    rintro (e | e | mem)
    · omega
    · omega
    · exact h2 mem
  · have h3 := big (3*2^k+1) (by omega)
    rintro (e | mem)
    · omega
    · exact h3 mem
  · intro a hm
    rcases hm with h | h | h | h
    · omega
    · omega
    · omega
    · have := ha a h
      omega

def gap (a b : Nat) := a-b + (b-a)

def Band (k d : Nat) : Prop :=
  (1 ≤ d ∧ d ≤ 3*2^k) ∨ (4*2^k+2 ≤ d ∧ d ≤ target k)

set_option maxHeartbeats 1000000 in
theorem spectrum (k s : Nat) :
    Reach (weights k) s ↔ Band k (gap s (target k)) := by
  have hp : 0 < 2^k := Nat.pow_pos (by decide)
  simp only [weights, insert, binary, Band, gap, target]
  omega

theorem impossible (k : Nat) : ¬ Reach (weights k) (target k) := by
  rw [spectrum]
  unfold Band gap
  omega

theorem residue_le (a b d : Nat) (h : a ≤ b) :
    a % d = b % d ↔ d ∣ b-a := by
  constructor
  · intro e
    have h1 := Nat.mod_add_div a d
    have h2 := Nat.mod_add_div b d
    have key : b-a = d*(b/d) - d*(a/d) := by omega
    rw [key]
    exact Nat.dvd_sub (Nat.dvd_mul_right _ _) (Nat.dvd_mul_right _ _)
  · intro dv
    have key : (a + (b-a)) % d = a % d := by
      rw [Nat.add_mod, Nat.dvd_iff_mod_eq_zero.mp dv, Nat.add_zero, Nat.mod_mod]
    rw [Nat.add_sub_of_le h] at key
    exact key.symm

theorem residue (a b d : Nat) : a % d = b % d ↔ d ∣ gap a b := by
  unfold gap
  rcases Nat.le_total a b with h | h
  · rw [Nat.sub_eq_zero_of_le h, Nat.zero_add, residue_le a b d h]
  · rw [Nat.sub_eq_zero_of_le h, Nat.add_zero, eq_comm, residue_le b a d h]

theorem grouped (a b : Nat) (ds : List Nat) :
    (∀ d ∈ ds, a % d = b % d) ↔ period ds ∣ gap a b := by
  induction ds with
  | nil => simp [period]
  | cons d ds ih =>
    rw [List.forall_mem_cons, ih, residue, period]
    exact ⟨fun ⟨h,g⟩ => Nat.lcm_dvd h g, fun h =>
      ⟨Nat.dvd_trans (Nat.dvd_lcm_left _ _) h, Nat.dvd_trans (Nat.dvd_lcm_right _ _) h⟩⟩

theorem band_divisor {k x d : Nat} (hx : Band k x) (hd : d ∣ x) : Band k d := by
  unfold Band target at *
  have hx' : 0 < x := by omega
  have le := Nat.le_of_dvd hx' hd
  have pos : 0 < d := Nat.pos_of_dvd_of_pos hd hx'
  by_cases small : d ≤ 3*2^k
  · exact Or.inl ⟨pos, small⟩
  have eq : x = d := by
    obtain ⟨q, he⟩ := hd
    rcases Nat.lt_or_ge q 2 with hq | hq
    · have : q = 0 ∨ q = 1 := by omega
      rcases this with rfl | rfl <;> simp at he <;> omega
    · have := Nat.mul_le_mul_left d hq
      omega
  rwa [← eq]

theorem classification (k : Nat) (ds : List Nat) : Pass k ds ↔ Band k (period ds) := by
  constructor
  · rintro ⟨u,hu,hm⟩
    exact band_divisor ((spectrum k u.sum).mp ⟨u,hu,rfl⟩) ((grouped _ _ _).mp hm)
  · intro h
    have le : period ds ≤ target k := by unfold Band target at *; omega
    have hg : gap (target k - period ds) (target k) = period ds := by unfold gap; omega
    obtain ⟨u, hu, hs⟩ := (spectrum k (target k - period ds)).mpr (hg.symm ▸ h)
    refine ⟨u, hu, (grouped _ _ _).mpr ?_⟩
    rw [hs, hg]
    exact Nat.dvd_refl _

theorem first_failure (k : Nat) :
    (∀ d : Nat, 1 ≤ d → d ≤ 3*2^k → Pass k [d]) ∧ ¬ Pass k [3*2^k+1] := by
  simp only [classification, Band, period, Nat.lcm_one_right]
  constructor
  · intro d h1 h2
    exact Or.inl ⟨h1, h2⟩
  · omega


theorem period_bound (B : Nat) (ds : List Nat) (h : ∀ d ∈ ds, 1 ≤ d ∧ d ≤ B) :
    1 ≤ period ds ∧ period ds ≤ B ^ ds.length := by
  induction ds with
  | nil => simp [period]
  | cons d ds ih =>
    rw [List.forall_mem_cons] at h
    obtain ⟨⟨hd,le⟩,ht⟩ := h
    obtain ⟨hp,hi⟩ := ih ht
    rw [period, List.length_cons, Nat.pow_succ, Nat.mul_comm (B^ds.length)]
    refine ⟨Nat.pos_of_ne_zero (Nat.lcm_ne_zero (by omega) (by omega)), ?_⟩
    have dv : Nat.lcm d (period ds) ∣ d * period ds :=
      Nat.lcm_dvd (Nat.dvd_mul_right _ _) (Nat.dvd_mul_left _ _)
    exact Nat.le_trans (Nat.le_of_dvd (Nat.mul_pos hd hp) dv) (Nat.mul_le_mul le hi)

theorem small_groups (k B n : Nat) (ds : List Nat)
    (hb : 0 < B) (h : ∀ d ∈ ds, 1 ≤ d ∧ d ≤ B) (hl : ds.length ≤ n)
    (hs : B^n ≤ 3*2^k) : Pass k ds := by
  obtain ⟨hp,hu⟩ := period_bound B ds h
  exact (classification k ds).mpr (Or.inl ⟨hp, Nat.le_trans hu
    (Nat.le_trans (Nat.pow_le_pow_right hb hl) hs)⟩)

theorem example32 :
    (∀ ds : List Nat, (∀ d ∈ ds, 1 ≤ d ∧ d ≤ 1024) → ds.length ≤ 3 → Pass 32 ds) ∧
    ¬ Pass 32 [1021,1022,1023,1024] := by
  constructor
  · intro ds hm hl
    exact small_groups 32 1024 3 ds (by decide) hm hl (by decide)
  · rw [classification]
    unfold Band target period
    decide

inductive Split : List Nat → List Nat → List Nat → Prop where
  | nil : Split [] [] []
  | left (a) {w u v} : Split w u v → Split (a::w) (a::u) v
  | right (a) {w u v} : Split w u v → Split (a::w) u (a::v)

theorem complement {u w : List Nat} (hu : u.Sublist w) :
    ∃ v : List Nat, Split w u v ∧ v.Sublist w ∧ u.sum + v.sum = w.sum := by
  induction hu with
  | slnil => exact ⟨[], .nil, .slnil, rfl⟩
  | cons a _ ih =>
    obtain ⟨v, hs, hv, he⟩ := ih
    exact ⟨a::v, .right a hs, hv.cons₂ a, by simp only [List.sum_cons]; omega⟩
  | cons₂ a _ ih =>
    obtain ⟨v, hs, hv, he⟩ := ih
    exact ⟨v, .left a hs, hv.cons a, by simp only [List.sum_cons]; omega⟩

theorem two_witnesses {w : List Nat} {t : Nat} {ds : List Nat}
    (hw : w.sum = 2*t) (h : Test w t ds) :
    ∃ u v : List Nat, Split w u v ∧ u.Sublist w ∧ v.Sublist w ∧
      (∀ d ∈ ds, u.sum % d = t % d) ∧ (∀ d ∈ ds, v.sum % d = t % d) := by
  obtain ⟨u,hu,hm⟩ := h
  obtain ⟨v,hs,hv,he⟩ := complement hu
  refine ⟨u,v,hs,hu,hv,hm, (grouped _ _ _).mpr ?_⟩
  have eq : gap v.sum t = gap u.sum t := by unfold gap; omega
  rw [eq]
  exact (grouped _ _ _).mp hm

end SubsetResidues

namespace DenseResidues
open SubsetResidues

def block : Nat → List Nat
  | 0 => [4,3,2]
  | k+1 => 6*2^k :: block k

def weights (k : Nat) := (6*2^k+1) :: block k

def target (k : Nat) := 6*2^k+2

theorem block_data (k : Nat) :
    (block k).length = k+3 ∧ (block k).sum = 6*2^k+3 ∧
    (block k).Nodup ∧ (∀ a ∈ block k, 2 ≤ a ∧ a < 6*2^k) := by
  induction k with
  | zero => simp [block]
  | succ k ih =>
    obtain ⟨hl,hs,hn,ha⟩ := ih
    have h : 0 < 2^k := Nat.pow_pos (by decide)
    rw [block, List.length_cons, List.sum_cons, List.nodup_cons, Nat.pow_succ]
    refine ⟨by omega, by omega, ⟨fun hx => (Nat.lt_irrefl _) (ha _ hx).2, hn⟩, ?_⟩
    intro a hm
    rcases List.mem_cons.mp hm with rfl | hm
    · omega
    · have := ha a hm
      omega

theorem data (k : Nat) :
    (weights k).length = k+4 ∧ (weights k).sum = 2*target k ∧
    (weights k).Nodup ∧ (∀ a ∈ weights k, 2 ≤ a ∧ a < target k) := by
  obtain ⟨hl,hs,hn,ha⟩ := block_data k
  have h : 0 < 2^k := Nat.pow_pos (by decide)
  unfold weights target
  rw [List.length_cons, List.sum_cons, List.nodup_cons]
  refine ⟨by omega, by omega, ⟨?_, hn⟩, ?_⟩
  · intro hx
    have := ha _ hx
    omega
  intro a hm
  rcases List.mem_cons.mp hm with rfl | hm
  · omega
  · have := ha a hm
    omega

theorem block_reach (k s : Nat) :
    Reach (block k) s ↔ s = 0 ∨ (2 ≤ s ∧ s ≤ 6*2^k+1) ∨ s = 6*2^k+3 := by
  induction k generalizing s with
  | zero =>
    have nil : ∀ t, Reach [] t ↔ t = 0 := by simp [Reach, List.sublist_nil, eq_comm]
    simp only [block, SubsetResidues.insert, nil, Nat.pow_zero]
    omega
  | succ k ih =>
    have h : 0 < 2^k := Nat.pow_pos (by decide)
    rw [block, SubsetResidues.insert, ih, ih, Nat.pow_succ]
    omega

def Band (k d : Nat) := (1 ≤ d ∧ d ≤ 6*2^k) ∨ d = target k

theorem spectrum (k s : Nat) :
    Reach (weights k) s ↔ Band k (gap s (target k)) := by
  have h : 0 < 2^k := Nat.pow_pos (by decide)
  simp only [weights, SubsetResidues.insert, block_reach, Band, gap, target]
  omega

theorem impossible (k : Nat) : ¬ Reach (weights k) (target k) := by
  rw [spectrum]
  unfold Band gap target
  omega

theorem classification (k : Nat) (ds : List Nat) :
    Test (weights k) (target k) ds ↔ Band k (period ds) := by
  constructor
  · rintro ⟨u,hu,hm⟩
    have hx := (spectrum k u.sum).mp ⟨u,hu,rfl⟩
    have hd := (grouped _ _ _).mp hm
    generalize gap u.sum (target k) = x at hx hd
    generalize period ds = d at hd ⊢
    unfold Band target at *
    have hp : 0 < 2^k := Nat.pow_pos (by decide)
    have hx' : 0 < x := by omega
    have le := Nat.le_of_dvd hx' hd
    have pos := Nat.pos_of_dvd_of_pos hd hx'
    by_cases small : d ≤ 6*2^k
    · omega
    obtain ⟨q, he⟩ := hd
    rcases Nat.lt_or_ge q 2 with hq | hq
    · have : q = 0 ∨ q = 1 := by omega
      rcases this with rfl | rfl <;> simp at he <;> omega
    · have := Nat.mul_le_mul_left d hq
      omega
  · intro h
    have le : period ds ≤ target k := by unfold Band target at *; omega
    have hg : gap (target k - period ds) (target k) = period ds := by unfold gap; omega
    obtain ⟨u, hu, hs⟩ := (spectrum k (target k - period ds)).mpr (hg.symm ▸ h)
    refine ⟨u, hu, (grouped _ _ _).mpr ?_⟩
    rw [hs, hg]
    exact Nat.dvd_refl _

theorem first_failure (k : Nat) :
    (∀ d : Nat, 1 ≤ d → d ≤ target k - 2 → Test (weights k) (target k) [d]) ∧
    ¬ Test (weights k) (target k) [target k - 1] := by
  simp only [classification, Band, period, Nat.lcm_one_right]
  unfold target
  constructor
  · intro d hd hu
    omega
  omega

end DenseResidues

namespace SubsetResidues

private theorem pull (l r : List Nat) (a : Nat) :
    (l ++ a :: r).sum = a + (l ++ r).sum ∧
    ∀ s, Reach (l ++ a :: r) s ↔ Reach (a :: (l ++ r)) s := by
  induction l with
  | nil => exact ⟨rfl, fun _ => Iff.rfl⟩
  | cons x l ih =>
    constructor
    · simp only [List.cons_append, List.sum_cons, ih.1]
      omega
    · intro s
      rw [List.cons_append, List.cons_append, insert, ih.2, ih.2]
      simp only [insert]
      rw [Nat.sub_sub, Nat.add_comm x a, ← Nat.sub_sub]
      simp only [and_or_left, ← and_assoc]
      rw [show (x ≤ s ∧ a ≤ s - x) ↔ (a ≤ s ∧ x ≤ s - a) by omega]
      simp only [or_assoc, or_left_comm, or_comm]

private theorem largest {w : List Nat} (h : w ≠ []) :
    ∃ (a : Nat) (v : List Nat), a ∈ w ∧ (∀ b ∈ v, b ≤ a) ∧
      v.length < w.length ∧ w.sum = a + v.sum ∧
      ∀ s, Reach w s ↔ Reach (a :: v) s := by
  cases he : w.max? with
  | none => exact (h (List.max?_eq_none_iff.mp he)).elim
  | some a =>
    obtain ⟨ha, hall⟩ := (List.max?_eq_some_iff Nat.le_refl (fun x y => by simp only [Nat.max_def]; split <;> simp) (fun _ _ _ => Nat.max_le)).mp he
    obtain ⟨l,r,rfl⟩ := List.mem_iff_append.mp ha
    refine ⟨a,l ++ r,ha,?_,by simp, pull _ _ _⟩
    intro b hb
    apply hall
    simp only [List.mem_append, List.mem_cons] at hb ⊢
    exact hb.imp_right Or.inr

private theorem fill (w : List Nat) (h : ∀ a ∈ w, ∀ s, s < a → Reach w s)
    (t : Nat) (ht : t ≤ w.sum) : Reach w t := by
  by_cases e : w = []
  · subst w
    simp at ht
    exact ⟨[], List.Sublist.refl _, ht.symm⟩
  obtain ⟨a,v,ha,hv,hlen,hs,hr⟩ := largest e
  have small (s : Nat) (lt : s < a) : Reach v s := by
    exact ((insert v a s).mp ((hr s).mp (h a ha s lt))).resolve_right (by omega)
  have recur := fill v (fun b hb s lt => small s (Nat.lt_of_lt_of_le lt (hv b hb)))
  apply (hr t).mpr
  rw [insert]
  by_cases lt : t < a
  · exact Or.inl (small t lt)
  · exact Or.inr ⟨by omega, recur (t-a) (by omega)⟩
termination_by w.length

theorem upper_bound {w : List Nat} {t : Nat} (balance : w.sum = 2*t)
    (light : ∀ a ∈ w, a < t) (no : ¬ Reach w t) :
    ∃ d, t < 2*d ∧ d < t ∧ ¬ Test w t [d] := by
  apply Classical.byContradiction
  intro fail
  have small (s : Nat) (lt : 2*s < t) : Reach w s := by
    by_cases hz : s = 0
    · exact ⟨[], List.nil_sublist _, hz.symm⟩
    let d := t-s
    have hd : t < 2*d := by dsimp [d]; omega
    have hp : Test w t [d] := Classical.byContradiction fun hn =>
      fail ⟨d,hd,by dsimp [d]; omega,hn⟩
    obtain ⟨u,hu,hm⟩ := hp
    obtain ⟨v,_,hv,he⟩ := complement hu
    have ne : u.sum ≠ t := fun h => no ⟨u,hu,h⟩
    obtain ⟨q,hq⟩ := (residue u.sum t d).mp (hm d (by simp))
    unfold gap at hq
    have h : q = 1 := by
      by_cases hq0 : q = 0
      · rw [hq0,Nat.mul_zero] at hq
        omega
      by_cases hq2 : 2 ≤ q
      · have := Nat.mul_le_mul_left d hq2
        omega
      omega
    rw [h,Nat.mul_one] at hq
    dsimp [d] at hq
    rcases Nat.le_total u.sum t with h | h
    · exact ⟨u,hu,by omega⟩
    · exact ⟨v,hv,by omega⟩
  apply no
  apply fill w _ t (by omega)
  intro a ha s hs
  by_cases h : 2*a ≤ t
  · exact small s (by omega)
  obtain ⟨l,r,rfl⟩ := List.mem_iff_append.mp ha
  have ht := light a ha
  have move := (pull l r a).2
  have low := (move (t-a)).mp (small (t-a) (by omega))
  rw [insert] at low
  exfalso
  apply no
  apply (move t).mpr
  rw [insert]
  exact Or.inr ⟨by omega,low.resolve_right (by omega)⟩

end SubsetResidues

namespace DenseResidues
open SubsetResidues

theorem sharpness (bound : Nat) :
    ∃ (t : Nat) (w : List Nat), bound < t ∧ w.sum = 2*t ∧ w.Nodup ∧
      (∀ a ∈ w, 0 < a ∧ a < t) ∧ ¬ Reach w t ∧
      (∀ d : Nat, 1 ≤ d → d ≤ t-2 → Test w t [d]) ∧ ¬ Test w t [t-1] := by
  obtain ⟨_,hs,hn,ha⟩ := data bound
  have hp : bound < 2^bound := Nat.lt_pow_self (by decide)
  refine ⟨target bound, weights bound, by unfold target; omega, hs, hn, ?_,
    impossible bound, first_failure bound⟩
  intro a hm
  have := ha a hm
  omega

end DenseResidues
