"""A minimal LTL/PLTL parser producing a real AST, plus two structural complexity metrics
over it (`ast_size`, `temporal_depth`) -- "option 1" of the two academically-grounded
alternatives discussed for replacing the ladder fixture's current `len(formula)` proxy (see
tests/test_splitter_complexity_ladder.py's `test_complexity_increases_monotonically_by_formula_length`).
`spot_complexity.py` is "option 2": the same question answered by shelling out to Spot's
`ltlfilt` instead of parsing by hand, for both options to be compared against each other.

This parser is scoped to the grammar this project's formulas use (both pt and ft forms), not a
general-purpose LTL/PSL parser. FRET's own output is fully parenthesized, but formulas typed or
edited by hand, or produced by the LLM, often drop the outer parentheses ("a -> (F b)"), so
binary operators are parsed with the usual precedence (see the parser section below).

Typed comparisons ("x > 10", "mode = 0", "y = mode") are parsed as one atomic `Comparison` node
(matching how `typed_atoms.extract_typed_comparisons` already treats them elsewhere in this
project), not decomposed into a separate node for the variable/operator/literal -- the comparison
itself is the atomic proposition, exactly as Strix/Spot/SPIN already treat it (see
equivalence_check.py's Spot handling, which quotes the whole comparison text as one opaque
atomic proposition for the same reason)."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Unary temporal operators: next (X), eventually (F), globally (G) -- future; yesterday (Y),
# zyesterday/weak-yesterday (Z), once (O), historically (H) -- past. All MLTL-boundable
# ("F[0,5]", "O[0,4]", etc.), even though this fixture only actually bounds F and O.
_UNARY_TEMPORAL = {"X", "F", "G", "Y", "Z", "O", "H"}

# Binary temporal operators: until (U), since (S), release (R/V), weak-until (W).
_BINARY_TEMPORAL = {"U", "S", "R", "V", "W"}

_PROPOSITIONAL_BINARY = {"&", "|", "->", "<->", "xor"}
_COMPARISON_OPS = {"=", "!=", "<=", ">=", "<", ">"}
_LITERALS = {"TRUE", "True", "true", "FALSE", "False", "false"}

_TOKEN_RE = re.compile(
    r"""
      (?P<ws>\s+)
    | (?P<iff><->)
    | (?P<imp>->)
    | (?P<le><=)
    | (?P<ge>>=)
    | (?P<ne>!=)
    | (?P<lparen>\()
    | (?P<rparen>\))
    | (?P<lbrack>\[)
    | (?P<rbrack>\])
    | (?P<comma>,)
    | (?P<amp>&)
    | (?P<pipe>\|)
    | (?P<not>!)
    | (?P<lt><)
    | (?P<gt>>)
    | (?P<eq>=)
    | (?P<num>-?\d+(?:\.\d+)?)
    | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    """,
    re.VERBOSE,
)


class LtlParseError(ValueError):
    """The formula doesn't fit the grammar this parser handles -- this project's own
    FRET-derived pt/ft syntax (see the module docstring), not general LTL/PSL."""


# -- AST ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Atom:
    """A bare proposition reference -- almost always a declared variable name."""

    name: str


@dataclass(frozen=True)
class Literal:
    """FRET's own "FALSE"/"TRUE" literal, e.g. inside "(O[0,4] (Z FALSE))"."""

    value: bool


@dataclass(frozen=True)
class Comparison:
    """One typed comparison ("x > 10", "mode = 0", "y = mode"), kept as a single atomic
    proposition -- see the module docstring for why this isn't decomposed further."""

    op: str
    variable: str
    rhs: str


@dataclass(frozen=True)
class Not:
    operand: "Node"


@dataclass(frozen=True)
class UnaryTemporal:
    op: str
    operand: "Node"
    bounds: tuple[int, int] | None = None


@dataclass(frozen=True)
class BinaryOp:
    op: str
    left: "Node"
    right: "Node"


Node = Atom | Literal | Comparison | Not | UnaryTemporal | BinaryOp


# -- tokenizer -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Token:
    kind: str
    text: str


def _tokenize(formula: str) -> list[_Token]:
    tokens: list[_Token] = []
    pos = 0
    while pos < len(formula):
        match = _TOKEN_RE.match(formula, pos)
        if not match or match.end() == pos:
            raise LtlParseError(f"unrecognized character at position {pos}: {formula[pos:pos + 20]!r}")
        pos = match.end()
        kind = match.lastgroup
        if kind == "ws":
            continue
        tokens.append(_Token(kind, match.group()))
    return tokens


# -- parser --------------------------------------------------------------------------------------
#
# Precedence climbing, lowest-binding first: <->, -> (right-associative), xor, |, &, then the
# binary temporal operators (U/S/R/V/W). Unary operators (!, X/F/G/Y/Z/O/H) bind tightest.
# FRET's own output is fully parenthesized, so there this reduces to reading each "(...)";
# precedence only matters for formulas written or edited by hand, or by the LLM, where a
# top-level "a -> (F b)" without its outer parentheses is common. Redundant parentheses never
# become a node of their own.

_BINARY_LEVELS: tuple[tuple[frozenset[str], bool], ...] = (
    (frozenset({"<->"}), False),
    (frozenset({"->"}), True),
    (frozenset({"xor"}), False),
    (frozenset({"|"}), False),
    (frozenset({"&"}), False),
    (frozenset(_BINARY_TEMPORAL), False),
)
_KIND_TO_BINARY = {"amp": "&", "pipe": "|", "imp": "->", "iff": "<->"}


def parse_ltl(formula: str) -> Node:
    tokens = _tokenize(formula)
    if not tokens:
        raise LtlParseError("empty formula")
    node, pos = _parse_level(tokens, 0, 0)
    if pos != len(tokens):
        raise LtlParseError(f"unexpected trailing tokens: {[t.text for t in tokens[pos:]]}")
    return node


def _binary_op_at(tokens: list[_Token], pos: int) -> str | None:
    if pos >= len(tokens):
        return None
    tok = tokens[pos]
    if tok.kind in _KIND_TO_BINARY:
        return _KIND_TO_BINARY[tok.kind]
    if tok.kind == "ident" and (tok.text == "xor" or tok.text in _BINARY_TEMPORAL):
        return tok.text
    return None


def _parse_bounds(tokens: list[_Token], pos: int) -> tuple[tuple[int, int] | None, int]:
    if pos < len(tokens) and tokens[pos].kind == "lbrack":
        try:
            lo = int(tokens[pos + 1].text)
            pos = _expect(tokens, pos + 2, "comma")
            hi = int(tokens[pos].text)
        except (IndexError, ValueError) as exc:
            raise LtlParseError(f"malformed bound at position {pos}") from exc
        pos = _expect(tokens, pos + 1, "rbrack")
        return (lo, hi), pos
    return None, pos


def _parse_level(tokens: list[_Token], pos: int, level: int) -> tuple[Node, int]:
    if level == len(_BINARY_LEVELS):
        return _parse_expr(tokens, pos)
    ops, right_assoc = _BINARY_LEVELS[level]
    left, pos = _parse_level(tokens, pos, level + 1)
    while (op := _binary_op_at(tokens, pos)) in ops:
        bounds, pos = _parse_bounds(tokens, pos + 1)
        if right_assoc:
            right, pos = _parse_level(tokens, pos, level)
        else:
            right, pos = _parse_level(tokens, pos, level + 1)
        if bounds is not None:
            op = f"{op}[{bounds[0]},{bounds[1]}]"
        left = BinaryOp(op=op, left=left, right=right)
        if right_assoc:
            break
    return left, pos


def _parse_expr(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    """One unary-level operand: a parenthesized expression, a negation, a unary temporal
    operator applied to an operand, a literal, an atom or a typed comparison."""
    if pos >= len(tokens):
        raise LtlParseError("unexpected end of formula")
    tok = tokens[pos]

    if tok.kind == "lparen":
        node, pos = _parse_level(tokens, pos + 1, 0)
        pos = _expect(tokens, pos, "rparen")
        return node, pos

    if tok.kind == "not":
        operand, pos = _parse_expr(tokens, pos + 1)
        return Not(operand), pos

    if tok.kind == "ident" and tok.text in _UNARY_TEMPORAL:
        return _parse_unary_temporal(tokens, pos)

    if tok.kind == "ident" and tok.text in _LITERALS:
        return Literal(value=tok.text.lower() == "true"), pos + 1

    if tok.kind in ("ident", "num"):
        return _parse_atom_or_comparison(tokens, pos)

    raise LtlParseError(f"unexpected token {tok.text!r} at position {pos}")


def _parse_unary_temporal(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    op = tokens[pos].text
    bounds, pos = _parse_bounds(tokens, pos + 1)
    operand, pos = _parse_expr(tokens, pos)
    return UnaryTemporal(op=op, operand=operand, bounds=bounds), pos


def _parse_atom_or_comparison(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    name = tokens[pos].text
    pos += 1
    op_kind_to_text = {"eq": "=", "ne": "!=", "le": "<=", "ge": ">=", "lt": "<", "gt": ">"}
    if pos < len(tokens) and tokens[pos].kind in op_kind_to_text:
        op = op_kind_to_text[tokens[pos].kind]
        if pos + 1 >= len(tokens) or tokens[pos + 1].kind not in ("ident", "num"):
            raise LtlParseError(f"expected a value after {op!r} at position {pos}")
        rhs = tokens[pos + 1].text
        return Comparison(op=op, variable=name, rhs=rhs), pos + 2
    return Atom(name=name), pos


def _expect(tokens: list[_Token], pos: int, kind: str) -> int:
    if pos >= len(tokens) or tokens[pos].kind != kind:
        found = tokens[pos].text if pos < len(tokens) else "<end>"
        raise LtlParseError(f"expected {kind!r}, found {found!r} at position {pos}")
    return pos + 1


# -- complexity metrics ----------------------------------------------------------------------


def ast_size(node: Node) -> int:
    """Total AST node count -- every operator and every atom/literal/comparison counts once,
    regardless of identifier length, so (unlike `len(formula)`) this is blind to variable-name
    length and whitespace, and only grows with genuine structure."""
    if isinstance(node, (Atom, Literal, Comparison)):
        return 1
    if isinstance(node, Not):
        return 1 + ast_size(node.operand)
    if isinstance(node, UnaryTemporal):
        return 1 + ast_size(node.operand)
    if isinstance(node, BinaryOp):
        return 1 + ast_size(node.left) + ast_size(node.right)
    raise TypeError(f"unhandled node type: {type(node)!r}")  # pragma: no cover


def temporal_depth(node: Node) -> int:
    """Max count of temporal operators (G/F/X/U/R/V/W/H/O/S/Y/Z, bounded or not) along any
    root-to-leaf path. Propositional connectives (!, &, |, ->, <->, xor) and typed comparisons
    don't contribute -- this is specifically how deeply *temporal* nesting goes, which is what
    tends to make a formula hard for a model checker or a splitter's variable-independence
    reasoning, not propositional structure alone."""
    if isinstance(node, (Atom, Literal, Comparison)):
        return 0
    if isinstance(node, Not):
        return temporal_depth(node.operand)
    if isinstance(node, UnaryTemporal):
        return 1 + temporal_depth(node.operand)
    if isinstance(node, BinaryOp):
        bump = 1 if node.op.split("[")[0] in _BINARY_TEMPORAL else 0
        return bump + max(temporal_depth(node.left), temporal_depth(node.right))
    raise TypeError(f"unhandled node type: {type(node)!r}")  # pragma: no cover
