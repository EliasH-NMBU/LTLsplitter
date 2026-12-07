from __future__ import annotations

from dataclasses import dataclass, field

from ltlsplitter.core.models import (
    DecompositionValidation,
    FretImport,
    RealizabilityResult,
    SplitSuggestion,
    SubFormula,
)


@dataclass
class ProjectState:
    """In-memory state shared across wizard pages for a single FRET requirement being split,
    validated, and exported."""

    fret_import: FretImport | None = None
    fret_import_path: str = ""
    """Where fret_import was most recently loaded from -- the base a split's sub-formulas get
    appended to (as a new copy, never overwriting this file) when the user saves a split."""
    use_case_dir: str = ""
    """The use case's folder under the data root (core/evaluation_log.py), created on import:
    where the first split's save file goes by default and where page 2 logs every validation."""
    session_export_path: str = ""
    """Set once the first split of this import is saved -- every later split in the same
    session (i.e. before a fresh "Import FRET file...") is appended into this same file
    instead of prompting for a new file name each time, so splitting several requirements in
    one sitting produces one accumulating file rather than one file per split. Reset to ""
    on a new import (see ImportSplitPage._on_import_clicked), since that's a different base
    file with nothing of this session's saved in it yet."""
    selected_requirement_id: str | None = None
    recommended_split_reqids: set[str] = field(default_factory=set)
    """Populated by "LTLsplit search" (page 1) -- every leaf requirement the LLM recommended
    splitting, last time it was asked. Kept here (not just local widget state) so it survives
    whatever else changes the current selection; a reqid is removed the moment that
    requirement's split is actually accepted or rejected, since the recommendation has then
    been acted on and showing it as still-pending would be misleading."""
    search_results: dict[str, SplitSuggestion] = field(default_factory=dict)
    """Every verdict from the last "LTLsplit search", keyed by reqid -- including the "no split"
    ones, so selecting any searched requirement shows why, not just the highlighted ones."""
    split_suggestion: SplitSuggestion | None = None
    split_accepted: bool = False
    sub_formulas: list[SubFormula] = field(default_factory=list)
    validations: dict[tuple, DecompositionValidation] = field(default_factory=dict)
    """Every validation run this session, keyed by decomposition_key() -- the requirement plus
    the exact formulas of the original and each part. Page 2 shows only the one matching the
    current selection, so switching requirement starts clean and switching back shows the
    earlier result again; editing any formula changes the key, so a stale result never shows."""
    realizability_results: dict[str, RealizabilityResult] = field(default_factory=dict)
    """Keyed by tool name ("Strix", "Kind2") -- each checks realizability independently via a
    different algorithm (game synthesis vs. SMT/k-induction contract analysis), run side by
    side as a cross-check rather than one replacing the other."""
    generated_monitor_path: str = ""
    split_strength: int = 0
    """Page 1's split-strength slider (-2..2, llm_decompose.SPLIT_STRENGTHS); 0 = default prompts."""
    split_strengths: dict[str, int] = field(default_factory=dict)
    """The strength each requirement was last split with this session, for the evaluation log."""

    def decomposition_key(self) -> tuple | None:
        if self.fret_import is None or self.selected_requirement_id is None:
            return None
        req = self.fret_import.requirement(self.selected_requirement_id)
        if req is None:
            return None
        parts = tuple((s.id, s.pt_formula, s.ft_formula) for s in self.active_sub_formulas())
        return (req.reqid, req.pt_formula, req.ft_formula, parts)

    @property
    def validation(self) -> DecompositionValidation | None:
        """The validation of the decomposition currently selected, if it has been run."""
        key = self.decomposition_key()
        return self.validations.get(key) if key is not None else None

    @validation.setter
    def validation(self, value: DecompositionValidation | None) -> None:
        key = self.decomposition_key()
        if key is None:
            return
        if value is None:
            self.validations.pop(key, None)
        else:
            self.validations[key] = value

    def active_sub_formulas(self) -> list[SubFormula]:
        """What pages 2-4 operate on, in priority order: (1) a split just accepted in this
        session, (2) an already-saved split's children -- looked up by `parent_reqid`, so
        re-selecting a previously-split requirement (even after reloading the import, or
        without ever re-running the split in this session) still finds its real sub-formulas
        instead of looking "not split" -- or (3), if neither applies, a single sub-formula
        standing in for the unmodified original requirement."""
        if self.split_accepted and self.sub_formulas:
            return self.sub_formulas
        if self.fret_import is None or self.selected_requirement_id is None:
            return []
        req = self.fret_import.requirement(self.selected_requirement_id)
        if req is None:
            return []
        # Split parts only -- FRET's own child requirements aren't a decomposition of their parent.
        children = [r for r in self.fret_import.requirements if r.split_parent == req.reqid]
        if children:
            return [SubFormula(id=c.reqid, pt_formula=c.pt_formula, ft_formula=c.ft_formula) for c in children]
        return [SubFormula(id=req.reqid, pt_formula=req.pt_formula, ft_formula=req.ft_formula)]
