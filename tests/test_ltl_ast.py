"""Unit tests for ltl_ast.py's parser and its two structural complexity metrics, in isolation
from the ladder fixture (see test_splitter_complexity_ladder.py for the fixture-wide
monotonicity checks that use these same functions)."""

import pytest

from ltlsplitter.core.ltl_ast import (
    Atom,
    BinaryOp,
    Comparison,
    Literal,
    LtlParseError,
    Not,
    UnaryTemporal,
    ast_size,
    parse_ltl,
    temporal_depth,
)


def test_parses_bare_atom():
    assert parse_ltl("a") == Atom("a")


def test_parses_negation():
    assert parse_ltl("(! a)") == Not(Atom("a"))


def test_parses_plain_implication_without_counting_wrapping_parens_as_nodes():
    node = parse_ltl("(a -> b)")
    assert node == BinaryOp("->", Atom("a"), Atom("b"))
    assert ast_size(node) == 3  # ->, a, b -- the parens themselves aren't a node


def test_redundant_wrapping_parens_are_not_a_node():
    assert parse_ltl("((a))") == Atom("a")
    assert ast_size(parse_ltl("((a))")) == 1


def test_parses_unary_temporal_operator():
    node = parse_ltl("(G a)")
    assert node == UnaryTemporal(op="G", operand=Atom("a"))
    assert ast_size(node) == 2
    assert temporal_depth(node) == 1


def test_parses_bounded_unary_temporal_operator():
    node = parse_ltl("(F[0,5] a)")
    assert node == UnaryTemporal(op="F", operand=Atom("a"), bounds=(0, 5))
    assert ast_size(node) == 2
    assert temporal_depth(node) == 1


def test_parses_binary_temporal_until():
    node = parse_ltl("(a U b)")
    assert node == BinaryOp("U", Atom("a"), Atom("b"))
    assert temporal_depth(node) == 1  # until counts as temporal nesting, same as a unary op


def test_parses_binary_temporal_since():
    assert parse_ltl("(a S b)") == BinaryOp("S", Atom("a"), Atom("b"))


def test_parses_xor():
    node = parse_ltl("(a xor b)")
    assert node == BinaryOp("xor", Atom("a"), Atom("b"))
    assert temporal_depth(node) == 0  # xor is propositional, not temporal


def test_parses_typed_comparison_as_one_atomic_node():
    node = parse_ltl("(mode = 0)")
    assert node == Comparison(op="=", variable="mode", rhs="0")
    assert ast_size(node) == 1  # one atomic proposition, not variable/op/literal separately


def test_parses_variable_to_variable_comparison():
    assert parse_ltl("(y = mode)") == Comparison(op="=", variable="y", rhs="mode")


def test_parses_false_literal():
    node = parse_ltl("(Z FALSE)")
    assert node == UnaryTemporal(op="Z", operand=Literal(value=False))


def test_propositional_connectives_do_not_add_temporal_depth():
    # (a & b): both propositional, no G/F/X/etc anywhere -- depth must be 0.
    assert temporal_depth(parse_ltl("(a & b)")) == 0


def test_nested_temporal_operators_add_depth_along_the_path():
    # H (! (O a)) -- H wraps a negation wrapping O: two temporal operators on one path.
    node = parse_ltl("(H (! (O a)))")
    assert temporal_depth(node) == 2
    assert ast_size(node) == 4  # H, !, O, a


def test_sibling_temporal_operators_do_not_add_up_only_the_deepest_path_counts():
    # (G a) & (F (X b)) -- two branches; the deeper one (F then X) sets the depth, not the sum.
    node = parse_ltl("((G a) & (F (X b)))")
    assert temporal_depth(node) == 2


def test_rejects_unbalanced_parens():
    with pytest.raises(LtlParseError):
        parse_ltl("(G a")


def test_rejects_unrecognized_character():
    with pytest.raises(LtlParseError):
        parse_ltl("(a @ b)")


def test_rejects_trailing_garbage():
    with pytest.raises(LtlParseError):
        parse_ltl("(a & b) extra")


def test_top_level_binary_operator_without_outer_parentheses():
    # A real ft formula from a user session: FRET-style inside, but no outer "(...)".
    bare = "parallelGuidanceRequested -> (F (checkIMUConnection -> ParallelGuidanceMode))"
    assert parse_ltl(bare) == parse_ltl(f"({bare})")
    assert (ast_size(parse_ltl(bare)), temporal_depth(parse_ltl(bare))) == (6, 1)


def test_unparenthesized_operators_follow_precedence():
    a, b, c, d, e = (Atom(x) for x in "abcde")
    # & binds tighter than |, which binds tighter than ->; -> is right-associative
    assert parse_ltl("a & b | c -> d -> e") == BinaryOp(
        "->", BinaryOp("|", BinaryOp("&", a, b), c), BinaryOp("->", d, e)
    )
    # unary operators bind tighter than binary ones, including temporal U
    assert parse_ltl("G a U b") == BinaryOp("U", UnaryTemporal("G", a), b)
    assert parse_ltl("! a & b") == BinaryOp("&", Not(a), b)
