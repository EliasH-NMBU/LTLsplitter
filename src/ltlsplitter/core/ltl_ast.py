"""A minimal LTL/PLTL parser producing a real AST, plus two structural complexity metrics
over it (`ast_size`, `temporal_depth`) -- "option 1" of the two academically-grounded
alternatives discussed for replacing the ladder fixture's current `len(formula)` proxy (see
tests/test_splitter_complexity_ladder.py's `test_complexity_increases_monotonically_by_formula_length`).
`spot_complexity.py` is "option 2": the same question answered by shelling out to Spot's
`ltlfilt` instead of parsing by hand, for both options to be compared against each other.

This parser is deliberately scoped to exactly the grammar this project's own formulas use (both
pt and ft forms, confirmed against every requirement in splitter_complexity_ladder.json and the
real LiftPlusCruise fixture) -- not a general-purpose LTL/PSL parser. Every binary operation in
FRET's own output is already fully parenthesized ("(a & b)", never bare "a & b"), so this parser
leans on that rather than implementing operator-precedence climbing: inside any "(...)", the
content is either a unary-operator-prefixed operand, a left-OP-right pair, or a redundant wrap
around a single inner expression -- never an unparenthesized chain of several binary operators.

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
    """The formula doesn't fit the grammar this parser handles -- see the module docstring for
    exactly what that grammar is (this project's own FRET-derived pt/ft syntax, fully
    parenthesized, not general LTL/PSL)."""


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
# Every binary operation in this project's formulas is already fully parenthesized, so the only
# ambiguity ever faced inside a "(...)" is: unary-prefixed operand, left-OP-right pair, or a
# redundant single-expression wrap -- resolved by what the first token inside the parens is.


def parse_ltl(formula: str) -> Node:
    tokens = _tokenize(formula)
    if not tokens:
        raise LtlParseError("empty formula")
    node, pos = _parse_expr(tokens, 0)
    if pos != len(tokens):
        raise LtlParseError(f"unexpected trailing tokens: {[t.text for t in tokens[pos:]]}")
    return node


def _parse_expr(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    if pos >= len(tokens):
        raise LtlParseError("unexpected end of formula")
    tok = tokens[pos]

    if tok.kind == "lparen":
        node, pos = _parse_paren_body(tokens, pos + 1)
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
    pos += 1
    bounds = None
    if pos < len(tokens) and tokens[pos].kind == "lbrack":
        pos += 1
        lo = int(tokens[pos].text)
        pos = _expect(tokens, pos + 1, "comma")
        hi = int(tokens[pos].text)
        pos = _expect(tokens, pos + 1, "rbrack")
        bounds = (lo, hi)
    operand, pos = _parse_expr(tokens, pos)
    return UnaryTemporal(op=op, operand=operand, bounds=bounds), pos


def _parse_atom_or_comparison(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    name = tokens[pos].text
    pos += 1
    op_kind_to_text = {"eq": "=", "ne": "!=", "le": "<=", "ge": ">=", "lt": "<", "gt": ">"}
    if pos < len(tokens) and tokens[pos].kind in op_kind_to_text:
        op = op_kind_to_text[tokens[pos].kind]
        rhs = tokens[pos + 1].text
        return Comparison(op=op, variable=name, rhs=rhs), pos + 2
    return Atom(name=name), pos


def _parse_paren_body(tokens: list[_Token], pos: int) -> tuple[Node, int]:
    tok = tokens[pos]
    if tok.kind == "not" or (tok.kind == "ident" and tok.text in _UNARY_TEMPORAL):
        return _parse_expr(tokens, pos)

    left, pos = _parse_expr(tokens, pos)
    if pos < len(tokens) and tokens[pos].kind == "rparen":
        return left, pos  # redundant "(expr)" wrap -- not a node of its own

    op, pos = _parse_binary_operator(tokens, pos)
    bounds = None
    if pos < len(tokens) and tokens[pos].kind == "lbrack":
        pos += 1
        lo = int(tokens[pos].text)
        pos = _expect(tokens, pos + 1, "comma")
        hi = int(tokens[pos].text)
        pos = _expect(tokens, pos + 1, "rbrack")
        bounds = (lo, hi)
    right, pos = _parse_expr(tokens, pos)
    if bounds is not None:
        # Bounded *binary* temporal operators (e.g. MLTL's "a U[0,5] b") aren't produced by this
        # project's own formulas today, but the grammar allows for them rather than silently
        # dropping the bound if one ever shows up.
        return BinaryOp(op=f"{op}[{bounds[0]},{bounds[1]}]", left=left, right=right), pos
    return BinaryOp(op=op, left=left, right=right), pos


def _parse_binary_operator(tokens: list[_Token], pos: int) -> tuple[str, int]:
    tok = tokens[pos]
    kind_to_text = {"amp": "&", "pipe": "|", "imp": "->", "iff": "<->"}
    if tok.kind in kind_to_text:
        return kind_to_text[tok.kind], pos + 1
    if tok.kind == "ident" and (tok.text == "xor" or tok.text in _BINARY_TEMPORAL):
        return tok.text, pos + 1
    raise LtlParseError(f"expected a binary operator, found {tok.text!r} at position {pos}")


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
