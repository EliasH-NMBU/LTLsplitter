from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class VariableType(str, Enum):
    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    ENUM = "enum"


class VariableRole(str, Enum):
    """Environment (input) vs. system-controlled (output) vs. derived (internal) -- mirrors
    FRET's idType. Realizability only cares about input/output; internal variables are
    substituted via their `assignment` expression instead."""

    INPUT = "input"
    OUTPUT = "output"
    INTERNAL = "internal"


@dataclass
class Variable:
    name: str
    type: VariableType
    topic: str = ""
    """The ROS topic the generated Ogma monitor subscribes to for this variable's live value
    (see ogma.py's `_build_variable_db`). Empty means "not set yet" -- the monitor-export page
    seeds it to the default `/{name}` the first time it's shown, and the user can override it
    from there (e.g. when the real system actually publishes it under a different topic name)."""
    role: VariableRole = VariableRole.INPUT
    min_value: float | None = None
    max_value: float | None = None
    enum_values: list[str] = field(default_factory=list)
    assignment: str | None = None
    """For role=INTERNAL: the defining expression in SMV/Lustre-ish syntax (FRET's
    `assignment`), e.g. "distance_to_target > 3" -- used by the nuXmv/Spot/SPIN equivalence
    checks, which need a plain boolean/arithmetic expression."""
    copilot_assignment: str | None = None
    """Same, but in Copilot syntax (FRET's `copilotAssignment`), e.g.
    "distance_to_target > constant 3" -- used for Ogma export, which embeds it directly into
    generated Copilot/Haskell code."""


@dataclass
class Specification:
    requirement_id: str
    ltl_formula: str | None = None
    behavior_tree_xml: str | None = None
    variables: list[Variable] = field(default_factory=list)


@dataclass
class ConsistencyResult:
    consistent: bool
    conflicting_requirement_ids: list[str] = field(default_factory=list)
    details: str = ""


@dataclass
class RealizabilityResult:
    realizable: bool
    counterexample: str | None = None
    details: str = ""


@dataclass
class FretRequirement:
    """One requirement as imported from a FRET project export."""

    reqid: str
    fulltext: str
    pt_formula: str
    ft_formula: str
    variable_names: list[str] = field(default_factory=list)
    parent_reqid: str = ""
    """FRET's own convention for marking a requirement as a sub-part of another (seen in real
    FRET realizability exports) -- also what this project writes when a split's sub-formulas
    are saved back out, so the GUI can show them nested under the original they came from."""
    is_split_part: bool | None = None
    """Whether this requirement is a part of an LTLsplitter split of `parent_reqid`, as opposed
    to one of FRET's own child requirements (the Ventilator export has 41, e.g. FUN26 ->
    CONT33), which are ordinary requirements in their own right: never nested as a split,
    never replaced by a new split of their parent, never validated as its decomposition.
    Saved splits carry an `ltlsplit_part` marker; when it's absent (None here), a split part
    is recognised by its "<parent>.<n>" id, the only shape this project has ever written."""
    is_assumption: bool = False
    """Whether this is an environment assumption (a constraint the system benefits from but
    doesn't have to enforce itself) rather than a system guarantee. FRET's export has no
    structural field for this -- only a naming convention (e.g. "classifier_assumption") seen in
    real data -- so this is seeded as a heuristic default on import and left for the user to
    correct, never trusted silently. Guaranteeing an assumption as if it were a guarantee makes
    realizability checks fail on formulas the system never controlled in the first place (e.g.
    "classifier is in {0,1,2}" when classifier is an input)."""


    def __post_init__(self) -> None:
        if self.is_split_part is None:
            parent = self.parent_reqid
            suffix = self.reqid[len(parent) + 1:] if parent and self.reqid.startswith(parent + ".") else ""
            self.is_split_part = suffix.isdigit()

    @property
    def split_parent(self) -> str:
        """The requirement this is a split part of, or "" (also for FRET's own children)."""
        return self.parent_reqid if self.is_split_part else ""


@dataclass
class FretImport:
    """A whole FRET project export: every requirement and every variable it declares."""

    project: str
    requirements: list[FretRequirement] = field(default_factory=list)
    variables: list[Variable] = field(default_factory=list)

    def requirement(self, reqid: str) -> FretRequirement | None:
        return next((r for r in self.requirements if r.reqid == reqid), None)

    def leaf_requirements(self) -> list[FretRequirement]:
        """Every requirement that isn't itself the parent of others -- i.e. the "current" form
        of each original obligation: a split's sub-formulas once saved (see
        `fret_import.append_sub_formulas_and_save`), or the requirement's own formula if it was
        never split. A requirement that *has* children is excluded here since its own formula
        is logically superseded by them (stage 2 already proved they're equivalent to it), so
        including both would just be redundant, not wrong -- this is what "the entire system"
        means for a realizability check: every current obligation counted exactly once."""
        parent_ids = {r.split_parent for r in self.requirements if r.split_parent}
        return [r for r in self.requirements if r.reqid not in parent_ids]


@dataclass
class SplitSuggestion:
    should_split: bool
    rationale: str
    suggested_count: int = 1
    refactoring_opportunity: str = ""
    """Which opportunity from core/refactoring_catalogue.py the LLM identified, e.g.
    "large_requirement" or "lazy_requirement"."""


@dataclass
class Formalization:
    """An LLM translation of a natural-language requirement into LTL (llm_decompose.formalize)."""

    pt_formula: str
    ft_formula: str
    notes: str = ""


@dataclass
class SubFormula:
    id: str
    pt_formula: str
    ft_formula: str


@dataclass
class Counterexample:
    """A run on which the two sides of a checked "A <-> B" disagree, as a model checker found
    it (see core/counterexample.py)."""

    variables: list[str] = field(default_factory=list)
    """The free variables the tool chose values for, in display order. Internal variables were
    replaced by their definitions before the check, so they aren't among them."""
    steps: list[dict[str, bool | int]] = field(default_factory=list)
    """steps[i] holds every variable's value at step i of the run. Empty when the tool's output
    couldn't be read; `raw` still has it then."""
    loop_start: int | None = None
    """After the last step the run goes back to steps[loop_start] and repeats from there
    forever. None means the trace ends at the last step, and every continuation of it is a
    counterexample."""
    left: str = ""
    right: str = ""
    """The two sides of the checked biconditional, as the tool got them (ft form)."""
    left_holds: bool | None = None
    right_holds: bool | None = None
    """Whether each side holds on the run, evaluated by LTLsplitter itself; None if it couldn't
    be evaluated. On a correctly read counterexample the two differ."""
    raw: str = ""
    """The tool's own output for the trace."""

    @property
    def confirmed(self) -> bool:
        return None not in (self.left_holds, self.right_holds) and self.left_holds != self.right_holds


@dataclass
class ToolCheckResult:
    tool: str
    passed: bool
    details: str = ""
    status: str = ""
    """"pass", "fail" or "error" (tool missing/crashed/couldn't decide) -- `passed` alone can't
    tell a real negative verdict from a tool that never got an answer. Empty when unknown."""
    seconds: float | None = None
    """Wall-clock time this tool took for this one check, None if it wasn't timed."""
    timed_out: bool = False
    counterexample: Counterexample | None = None
    """The run the tool found on which the two checked formulas disagree, when it found one and
    can report it (SPIN only, for now): a FAIL of the soundness check, a PASS of a semantic-
    spread check."""


@dataclass
class DecompositionValidation:
    """Result of cross-checking a decomposition against its original formula with all
    available model checkers: one equivalence result per tool, plus one non-degeneracy
    result per tool per sub-formula."""

    equivalence: list[ToolCheckResult] = field(default_factory=list)
    nondegeneracy: dict[str, list[ToolCheckResult]] = field(default_factory=dict)
    seconds: float | None = None
    """Wall-clock time of the whole validation (every tool, soundness and semantic spread)."""
    timeouts: dict[str, float] = field(default_factory=dict)
    """Each tool's time limit per check (one tool, one formula), e.g. {"nuXmv": 120, ...}."""
    workers: int = 1
    """How many checks ran at once: 1 is one after another; more means the checks shared the
    CPU, so their times aren't directly comparable with a one-at-a-time run."""

    @property
    def all_passed(self) -> bool:
        if not self.equivalence:
            return False
        if not all(r.passed for r in self.equivalence):
            return False
        return all(r.passed for results in self.nondegeneracy.values() for r in results)
