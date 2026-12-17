import Std

namespace Residuals

variable {A B X Y : Type}

/-- The first argument supplies the already read bits. -/
def Live (f : X → Bool) : Prop := ∃ x, f x = true

def HasZero (C : A → X → Bool) : Prop := ∃ a, ¬ Live (C a)

/-- Exact count by a complete list without repetitions, using function equality. -/
def LiveCount (C : A → X → Bool) (n : Nat) : Prop :=
  ∃ fs : List (X → Bool), fs.Nodup ∧ fs.length = n ∧
    ∀ f, f ∈ fs ↔ Live f ∧ ∃ a, C a = f

def AllCount (C : A → X → Bool) (n : Nat) : Prop :=
  ∃ fs : List (X → Bool), fs.Nodup ∧ fs.length = n ∧
    ∀ f, f ∈ fs ↔ ∃ a, C a = f

def join (f : X → Bool) (g : Y → Bool) (p : X × Y) := f p.1 && g p.2

def product (C : A → X → Bool) (D : B → Y → Bool) (p : A × B) :=
  join (C p.1) (D p.2)

theorem live_join {f : X → Bool} {g : Y → Bool} :
    Live (join f g) ↔ Live f ∧ Live g := by
  constructor
  · rintro ⟨⟨x,y⟩, h⟩
    have h' := (Bool.and_eq_true _ _).mp h
    exact ⟨⟨x,h'.1⟩,⟨y,h'.2⟩⟩
  · rintro ⟨⟨x,hx⟩,⟨y,hy⟩⟩
    exact ⟨(x,y), (Bool.and_eq_true _ _).mpr ⟨hx,hy⟩⟩

/-- A nonempty rectangle determines both of its projections. -/
theorem join_injective {f f' : X → Bool} {g g' : Y → Bool}
    (hf : Live f) (hg : Live g) (h : join f g = join f' g') :
    f = f' ∧ g = g' := by
  obtain ⟨x,hx⟩ := hf
  obtain ⟨y,hy⟩ := hg
  have h' := congrFun h (x,y)
  simp [join,hx,hy] at h'
  constructor
  · funext a
    simpa [join,hy,h'.2] using congrFun h (a,y)
  · funext b
    simpa [join,hx,h'.1] using congrFun h (x,b)

theorem product_count {C : A → X → Bool} {D : B → Y → Bool} {m n : Nat}
    (hc : LiveCount C m) (hd : LiveCount D n) :
    LiveCount (product C D) (m*n) := by
  obtain ⟨fs,hfs,rfl,hf⟩ := hc
  obtain ⟨gs,hgs,rfl,hg⟩ := hd
  refine ⟨fs.flatMap (fun f => gs.map (join f)), ?_, ?_, ?_⟩
  · apply List.pairwise_flatMap.mpr
    constructor
    · intro f fm
      apply List.pairwise_map.mpr
      apply hgs.imp_of_mem
      intro g g' gm _ ne eq
      exact ne (join_injective ((hf f).mp fm).1 ((hg g).mp gm).1 eq).2
    · apply hfs.imp_of_mem
      intro f f' fm _ ne a am b bm
      obtain ⟨g,gm,rfl⟩ := List.mem_map.mp am
      obtain ⟨g',_,rfl⟩ := List.mem_map.mp bm
      intro eq
      exact ne (join_injective ((hf f).mp fm).1 ((hg g).mp gm).1 eq).1
  · clear hf hfs
    induction fs with
    | nil => simp
    | cons f fs ih => simp [ih,Nat.add_mul,Nat.add_comm]
  · intro k
    constructor
    · intro hk
      obtain ⟨f,fm,hm⟩ := List.mem_flatMap.mp hk
      obtain ⟨g,gm,rfl⟩ := List.mem_map.mp hm
      obtain ⟨lf,a,rfl⟩ := (hf f).mp fm
      obtain ⟨lg,b,rfl⟩ := (hg g).mp gm
      exact ⟨live_join.mpr ⟨lf,lg⟩, (a,b), rfl⟩
    · rintro ⟨lk,⟨a,b⟩,rfl⟩
      obtain ⟨lf,lg⟩ := live_join.mp lk
      exact List.mem_flatMap.mpr ⟨C a, (hf _).mpr ⟨lf,a,rfl⟩,
        List.mem_map.mpr ⟨D b, (hg _).mpr ⟨lg,b,rfl⟩, rfl⟩⟩

theorem product_zero (C : A → X → Bool) (D : B → Y → Bool) (a : A) (b : B) :
    HasZero (product C D) ↔ HasZero C ∨ HasZero D := by
  constructor
  · rintro ⟨⟨u,v⟩,h⟩
    by_cases hu : Live (C u)
    · exact Or.inr ⟨v,fun hv => h (live_join.mpr ⟨hu,hv⟩)⟩
    · exact Or.inl ⟨u,hu⟩
  · rintro (⟨u,h⟩ | ⟨v,h⟩)
    · exact ⟨(u,b),fun h' => h (live_join.mp h').1⟩
    · exact ⟨(a,v),fun h' => h (live_join.mp h').2⟩

theorem count_with_zero {C : A → X → Bool} {n : Nat}
    (hc : LiveCount C n) (p : Prop) [Decidable p] (hp : HasZero C ↔ p) :
    AllCount C (n + if p then 1 else 0) := by
  obtain ⟨fs,hn,hl,hf⟩ := hc
  have zero : ∀ f : X → Bool, ¬Live f → f = fun _ => false := by
    intro f h
    funext x
    exact Bool.eq_false_iff.mpr (fun hx => h ⟨x,hx⟩)
  by_cases h : p
  · obtain ⟨a,ha⟩ := hp.mpr h
    refine ⟨(fun _ => false) :: fs, ?_, by simp [h,hl], ?_⟩
    · simp [List.nodup_cons,hn,hf,Live]
    · intro f
      rw [List.mem_cons,hf]
      constructor
      · rintro (rfl | ⟨_,hr⟩)
        · exact ⟨a,zero _ ha⟩
        · exact hr
      · rintro ⟨b,rfl⟩
        by_cases hb : Live (C b)
        · exact Or.inr ⟨hb,b,rfl⟩
        · exact Or.inl (zero _ hb)
  · refine ⟨fs,hn,by simp [h,hl],?_⟩
    intro f
    rw [hf]
    constructor
    · exact And.right
    · rintro ⟨a,rfl⟩
      exact ⟨Classical.byContradiction (fun ha => h (hp.mp ⟨a,ha⟩)),a,rfl⟩

inductive Stage where
  | fresh | one | two | full
  deriving DecidableEq

open Stage

abbrev Pair := Bool × Bool
abbrev Triple := Bool × Bool × Bool

def readBits : Stage → Type
  | fresh => Unit
  | one   => Bool
  | two   => Pair
  | full  => Triple

def restBits : Stage → Type
  | fresh => Triple
  | one   => Pair
  | two   => Bool
  | full  => Unit

def clauses (a b c : Bool) := (a || b || c) && (!a || !b || !c)

def block : (s : Stage) → readBits s → restBits s → Bool
  | fresh, _, (a,b,c) => clauses a b c
  | one, a, (b,c) => clauses a b c
  | two, (a,b), c => clauses a b c
  | full, (a,b,c), _ => clauses a b c

theorem fresh_count : LiveCount (block fresh) 1 := by
  refine ⟨[block fresh ()],by simp,rfl,?_⟩
  intro f
  rw [List.mem_singleton]
  constructor
  · rintro rfl
    exact ⟨⟨(false,false,true),rfl⟩,(),rfl⟩
  · rintro ⟨_,⟨⟩,rfl⟩
    rfl

theorem one_count : LiveCount (block one) 2 := by
  refine ⟨[block one false, block one true],?_,rfl,?_⟩
  · simp only [List.nodup_cons, List.mem_singleton]
    have ne : block one false ≠ block one true := by
      intro h
      exact Bool.false_ne_true (congrFun h (false,false))
    simp [ne]
  · intro f
    rw [List.mem_cons,List.mem_singleton]
    constructor
    · rintro (rfl|rfl)
      · exact ⟨⟨(false,true),rfl⟩,false,rfl⟩
      · exact ⟨⟨(false,true),rfl⟩,true,rfl⟩
    · rintro ⟨_,a,rfl⟩
      cases a <;> simp

theorem two_count : LiveCount (block two) 3 := by
  refine ⟨[block two (false,false), block two (false,true), block two (true,true)],?_,rfl,?_⟩
  · have h₁ : block two (false,false) ≠ block two (false,true) := by
      intro h
      exact Bool.false_ne_true (congrFun h false)
    have h₂ : block two (false,false) ≠ block two (true,true) := by
      intro h
      exact Bool.false_ne_true (congrFun h false)
    have h₃ : block two (false,true) ≠ block two (true,true) := by
      intro h
      exact Bool.false_ne_true (congrFun h true).symm
    simp [List.nodup_cons,h₁,h₂,h₃]
  · intro f
    rw [List.mem_cons,List.mem_cons,List.mem_singleton]
    constructor
    · rintro (rfl|rfl|rfl)
      · exact ⟨⟨true,rfl⟩,(false,false),rfl⟩
      · exact ⟨⟨true,rfl⟩,(false,true),rfl⟩
      · exact ⟨⟨false,rfl⟩,(true,true),rfl⟩
    · rintro ⟨_,⟨a,b⟩,rfl⟩
      cases a <;> cases b
      · exact Or.inl rfl
      · exact Or.inr (Or.inl rfl)
      · right; left; funext c; cases c <;> rfl
      · exact Or.inr (Or.inr rfl)

theorem full_count : LiveCount (block full) 1 := by
  refine ⟨[fun _ => true],by simp,rfl,?_⟩
  intro f
  rw [List.mem_singleton]
  constructor
  · rintro rfl
    exact ⟨⟨(),rfl⟩,(false,false,true),rfl⟩
  · rintro ⟨⟨⟨⟩,h⟩,_⟩
    funext u
    cases u
    exact h

theorem block_zero (s : Stage) : HasZero (block s) ↔ s = full := by
  cases s
  · constructor
    · rintro ⟨⟨⟩,h⟩
      exact False.elim (h ⟨(false,false,true),rfl⟩)
    · simp
  · constructor
    · rintro ⟨a,h⟩
      exact False.elim (h ⟨(false,true),by cases a <;> rfl⟩)
    · simp
  · constructor
    · rintro ⟨⟨a,b⟩,h⟩
      exact False.elim (h ⟨!a,by cases a <;> cases b <;> rfl⟩)
    · simp
  · exact iff_of_true ⟨(false,false,false),by simp [Live,block,clauses]⟩ rfl

def bits (family : Stage → Type) : List Stage → Type
  | [] => Unit
  | s :: ss => family s × bits family ss

def formula : (ss : List Stage) → bits readBits ss → bits restBits ss → Bool
  | [] => fun _ _ => true
  | s :: ss => product (block s) (formula ss)

def assignment : (ss : List Stage) → bits readBits ss
  | [] => ()
  | s :: ss => ((match (motive := (t : Stage) → readBits t) s with
      | fresh => ()
      | one => false
      | two => (false,false)
      | full => (false,false,false)), assignment ss)

theorem exact_live (ss : List Stage) :
    LiveCount (formula ss) (2 ^ ss.count one * 3 ^ ss.count two) := by
  induction ss with
  | nil =>
    refine ⟨[fun _ => true],by simp,by simp,?_⟩
    intro f
    rw [List.mem_singleton]
    constructor
    · rintro rfl
      exact ⟨⟨(),rfl⟩,(),rfl⟩
    · rintro ⟨_,⟨⟩,rfl⟩
      rfl
  | cons s ss ih =>
    cases s
    · simpa [formula,List.count_cons] using product_count fresh_count ih
    · simpa [formula,List.count_cons,Nat.pow_succ,Nat.mul_assoc,Nat.mul_left_comm,Nat.mul_comm]
        using product_count one_count ih
    · simpa [formula,List.count_cons,Nat.pow_succ,Nat.mul_assoc,Nat.mul_left_comm,Nat.mul_comm]
        using product_count two_count ih
    · simpa [formula,List.count_cons] using product_count full_count ih

theorem exact_zero (ss : List Stage) : HasZero (formula ss) ↔ full ∈ ss := by
  induction ss with
  | nil => simp [HasZero,Live,formula,bits]
  | cons s ss ih =>
    rw [formula,product_zero _ _ (assignment (s::ss)).1 (assignment ss),block_zero,ih,
        List.mem_cons,eq_comm (a := s)]

theorem exact_total (ss : List Stage) :
    AllCount (formula ss)
      (2 ^ ss.count one * 3 ^ ss.count two + if full ∈ ss then 1 else 0) :=
  count_with_zero (exact_live ss) _ (exact_zero ss)

#print axioms product_count
#print axioms exact_live
#print axioms exact_zero
#print axioms exact_total

end Residuals
