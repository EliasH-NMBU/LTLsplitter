"""Counterexample traces: reading the run SPIN found out of its trail replay, and evaluating
future-time LTL on a run to check which side of "A <-> B" it satisfies.

A counterexample to "A <-> B" is an infinite run on which A and B disagree. SPIN gives it as a
lasso (a prefix, then a loop repeated forever), or, when its never claim terminates, as a
finite trace that every continuation turns into a counterexample. Each step of the run is one
valuation of the free variables."""

from __future__ import annotations

import operator
import re
from typing import Callable

from ltlsplitter.core.ltl_ast import Atom, BinaryOp, Comparison, Literal, Node, Not, UnaryTemporal, parse_ltl

Value = bool | int
Step = dict[str, Value]

# One assignment of the model's only process, as `spin -t -p` prints it, e.g.
#   "  2:	proc  0 (system:1) model.pml:7 (state 2)	[a = 1]"
# The never claim's own moves are printed as "proc  - (never_0:1) ...", so they never match.
_ASSIGNMENT_RE = re.compile(
    r"proc\s+\d+\s+\(system\b[^)]*\).*\[\s*([A-Za-z_]\w*)\s*=\s*(-?\d+|true|false)\s*\]\s*$"
)
_CONSTANTS = {"true": 1, "false": 0}
_CYCLE_MARK = "START OF CYCLE"
_TRAIL_END = ("spin: trail ends", "#processes")


def parse_spin_replay(output: str, variables: list[str]) -> tuple[list[dict[str, int]], int | None] | None:
    """The run in `spin -t -p` output for equivalence_check's free-running Promela model, whose
    one process assigns every variable once per step, in `variables` order, in one atomic block.

    Returns (steps, loop_start). steps[i] is the valuation at position i of the checked formula:
    the model's declared starting values are a dummy position the formula skips with X, so they
    aren't part of the run. After the last step the run continues at steps[loop_start];
    loop_start None means the trace ends there (SPIN's never claim terminated). Returns None if
    the output holds no complete step, or steps that don't have the model's shape."""
    if not variables:
        return None
    assignments: list[tuple[str, int]] = []
    before_cycle: int | None = None
    for line in output.splitlines():
        if line.startswith(_TRAIL_END):
            break  # what follows is the final state again, not more steps
        if _CYCLE_MARK in line:
            before_cycle = len(assignments)
            continue
        match = _ASSIGNMENT_RE.search(line)
        if match and match.group(1) in variables:
            name, text = match.groups()
            assignments.append((name, _CONSTANTS[text] if text in _CONSTANTS else int(text)))

    width = len(variables)
    steps: list[dict[str, int]] = []
    for start in range(0, len(assignments) - width + 1, width):  # a trailing partial step is dropped
        chunk = assignments[start:start + width]
        if [name for name, _ in chunk] != variables:
            return None
        steps.append(dict(chunk))
    if not steps:
        return None
    if before_cycle is None:
        return steps, None

    # The cycle starts at the state SPIN had reached when it printed the mark, and the trail
    # ends when the run is back in that same state.
    done, partial = divmod(before_cycle, width)
    if partial:
        # Mid-step: the loop starts with the step being taken, and the trail ends mid-step too
        # (that partial step was already dropped above).
        return steps, min(done, len(steps) - 1)
    if done == 0:
        return steps, 0  # back to the dummy start values, so the whole run repeats
    loop_start = min(done - 1, len(steps) - 1)
    if len(steps) > loop_start + 1 and steps[-1] == steps[loop_start]:
        steps.pop()  # the last step is the loop's first step again
    return steps, loop_start


# -- evaluating future-time LTL on a lasso -----------------------------------------------------

_PROPOSITIONAL: dict[str, Callable[[bool, bool], bool]] = {
    "&": lambda a, b: a and b,
    "|": lambda a, b: a or b,
    "->": lambda a, b: (not a) or b,
    "<->": lambda a, b: a == b,
    "xor": lambda a, b: a != b,
}
_COMPARE = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def holds_on_lasso(formula: str, steps: list[Step], loop_start: int) -> bool:
    """Whether the future-time `formula` holds at the first step of the infinite run
    steps[0], steps[1], ..., steps[-1], steps[loop_start], ..., steps[-1], steps[loop_start], ...

    Raises ValueError (LtlParseError is one) for what it can't evaluate: past-time or bounded
    operators, or a variable without a value in the run."""
    if not steps or not 0 <= loop_start < len(steps):
        raise ValueError("empty run or loop start outside it")
    successor = list(range(1, len(steps))) + [loop_start]
    return _truth(parse_ltl(formula), steps, successor)[0]


def _fixpoint(successor: list[int], start: bool, step: Callable[[int, bool], bool]) -> list[bool]:
    """values[i] = step(i, values[successor[i]]), iterated from all-`start` until stable: from
    all-False the least fixpoint (U, F: something must eventually happen), from all-True the
    greatest (R, W, G: something may hold forever) -- exactly the until/release semantics on a
    lasso."""
    values = [start] * len(successor)
    changed = True
    while changed:
        changed = False
        for i in reversed(range(len(successor))):
            new = step(i, values[successor[i]])
            if new != values[i]:
                values[i], changed = new, True
    return values


def _value(step: Step, name: str) -> Value:
    if name not in step:
        raise ValueError(f"no value for {name!r} in the run")
    return step[name]


def _operand(step: Step, text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return float(_value(step, text))


def _truth(node: Node, steps: list[Step], successor: list[int]) -> list[bool]:
    """The node's truth value at every step of the lasso."""
    if isinstance(node, Literal):
        return [node.value] * len(steps)
    if isinstance(node, Atom):
        return [bool(_value(step, node.name)) for step in steps]
    if isinstance(node, Comparison):
        compare = _COMPARE[node.op]
        return [compare(float(_value(step, node.variable)), _operand(step, node.rhs)) for step in steps]
    if isinstance(node, Not):
        return [not v for v in _truth(node.operand, steps, successor)]
    if isinstance(node, UnaryTemporal):
        if node.bounds is not None or node.op not in ("X", "F", "G"):
            raise ValueError(f"can't evaluate {node.op}{'[...]' if node.bounds else ''} on a run")
        a = _truth(node.operand, steps, successor)
        if node.op == "X":
            return [a[successor[i]] for i in range(len(steps))]
        if node.op == "F":
            return _fixpoint(successor, False, lambda i, nxt: a[i] or nxt)
        return _fixpoint(successor, True, lambda i, nxt: a[i] and nxt)
    if isinstance(node, BinaryOp):
        a = _truth(node.left, steps, successor)
        b = _truth(node.right, steps, successor)
        if node.op in _PROPOSITIONAL:
            combine = _PROPOSITIONAL[node.op]
            return [combine(x, y) for x, y in zip(a, b)]
        if node.op == "U":
            return _fixpoint(successor, False, lambda i, nxt: b[i] or (a[i] and nxt))
        if node.op == "W":
            return _fixpoint(successor, True, lambda i, nxt: b[i] or (a[i] and nxt))
        if node.op in ("R", "V"):
            return _fixpoint(successor, True, lambda i, nxt: b[i] and (a[i] or nxt))
        raise ValueError(f"can't evaluate {node.op} on a run")
    raise ValueError(f"unhandled node {node!r}")  # pragma: no cover
