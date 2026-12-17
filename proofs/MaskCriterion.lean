
namespace Masked
open Preview

/-- A single selector works on all tables. Its conflict cutoff may depend
    on the input, even though the necessary coverage bound is uniform. -/
theorem exactMask (W E : Table) (finiteW : LocallyFinite W)
    (finiteE : LocallyFinite E) (future : Forward E)
    (past : HasPast W) (nested : Nested W) :
    Feasible W E ↔ Covered W E :=
  ⟨necessary finiteW future, sufficient finiteE future past nested⟩

end Masked
