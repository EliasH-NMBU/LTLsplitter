# Tool notes

Detailed findings behind the tool integrations, moved out of the README. Everything here was confirmed against the installed binaries.

## Which LTL form each tool gets

FRET exports every requirement in both a **past-time** form (`H`/`O`/`S`/`Y`, what the FRET/Ogma ecosystem calls pmLTL) and a **future-time** form (`G`/`F`/`X`/`U`). This pipeline doesn't pick just one -- each external tool gets whichever form it actually understands, confirmed empirically against the installed binaries, not assumed. It turns out **only nuXmv supports past-time operators** -- Spot and SPIN both only parse future-time LTL (`H`/`O` fail to parse on Spot; SPIN doesn't have the concept at all):

- **nuXmv** validates the **pt** form -- the same form that ultimately ships to Ogma.
- **Spot** and **SPIN** both validate the **ft** form instead. Rather than implementing general past→future LTL translation (an open research problem -- see `docs/pipeline-design-research.md`), the LLM decomposition step is asked to produce both forms for each sub-formula directly, the same way FRET itself carries both forms per requirement.
- **Strix** (stage 3, realizability) also only parses future-time LTL -- `strix -f "H (x -> y)"` fails with a parser error (`no viable alternative at input 'H'`). So Strix's half of stage 3 is built from the **ft** forms, not pt.
- **Kind2** (stage 3, realizability) is the other way round: it has no built-in past-time operator at all (`H` is an undefined identifier to it, confirmed against the real binary -- it's plain Lustre, not FRET's older CoCoSpec dialect, despite FRET's own `CoCoSpecCode` export field suggesting otherwise). Rather than a general LTL-to-Lustre compiler, `kind2_check.py` hand-compiles the specific `H (...)` shape FRET always produces into a Lustre ghost variable recurring on `pre` (`h = BODY and (true -> pre h)`), so Kind2's half of stage 3 is built from the **pt** forms.
- **Ogma** (stage 5) is given **only** the **pt** forms -- Copilot has no future-time support at all, not just a preference for past-time; see the nested-operator note below for what happens if a future-time formula ever reaches it anyway (nothing in this pipeline's own flow sends one, but it's not enforced at the API boundary either).

SPIN also needs its own operator spelling translated: `spin -f` uses symbolic `[]`/`<>` for always/eventually rather than the keywords `G`/`F` that every other tool here and FRET's export both use (`X`/`U`/`R`/`V`/`!`/`&`/`|`/`->`/`<->` all already match). `equivalence_check.py`'s `_to_spin_syntax()` does this translation before every `spin -f` call -- confirmed against the real binary.

## How FRET exports are read

`core/fret_import.py` reads `ptExpanded`/`pt` for the past-time form, and prefers `ftInfAUExpanded` over `ftExpanded`/`ft` for the future-time form -- `ft`/`ftExpanded` encode FRET's finite-trace semantics via a special `LAST` atomic proposition (e.g. `"LAST V (...)"`) that Spot/SPIN don't know about, while `ftInfAUExpanded` is the same obligation in plain infinite-trace future LTL. This was confirmed against a real FRET export, not assumed -- see a worked example under `tests/fixtures/sRobotFRETfile.json`.

`Internal`-role variables (derived propositions, e.g. `dgt_3 := distance_to_target > 3`) carry two expressions: `assignment` (plain/Lustre-ish syntax, used as a nuXmv `DEFINE` during equivalence checking) and `copilotAssignment` (Copilot syntax, embedded into the generated monitor by Ogma) -- these are genuinely different syntaxes for the same thing, not redundant fields.

## Typed/arithmetic FRET variables and the boolean-only LTL tools (stages 2 and 3)

**nuXmv and Kind2 are the only two tools in this pipeline with native typed/arithmetic variables** -- nuXmv has real `VAR`/`DEFINE` declarations with actual integer/enum domains, and Kind2's Lustre has real `int`/`real` stream types. Strix, Spot, and SPIN's LTL grammars, by contrast, are all fundamentally **propositional**: an atomic proposition is just an opaque boolean label to them, not a typed comparison with its own semantics. Confirmed directly against all three installed binaries, each fails differently on a bare `classifier = 1`:

- `strix -f "G ((classifier = 1) -> x)"` → `no viable alternative at input '((classifier='`
- `ltlfilt -f "G(distance_to_target > 3)"` → `syntax error, unexpected invalid token`
- `spin -f "!(distance_to_target > 3)"` → actually **parses fine** -- SPIN's own LTL parser accepts an arbitrary expression as a literal atomic proposition, unlike Strix/Spot. The real bug was downstream, in this project's own Promela model generator (see below), not SPIN's parser.

Since every one of these three tools genuinely only reasons about opaque boolean propositions, `core/typed_atoms.py`'s `extract_typed_comparisons()` finds every `variable OP literal` comparison in a formula (e.g. `"classifier = 1"`) against the set of non-boolean variable names, and each tool integration turns that comparison into something its own grammar accepts as one single, consistent, opaque proposition -- **not** three copies of the same fix, since each tool needed a different mechanism:

- **Spot** accepts a double-quoted string as a native opaque atomic proposition (confirmed against the real binary), so `_check_tautology_spot` just quotes each comparison in place: `"classifier = 1"` — no renaming needed, and identical text is automatically the identical proposition everywhere it recurs.
- **Strix** has no equivalent -- it crashes outright (`IllegalArgumentException`) on a quoted atomic proposition, confirmed empirically -- so `check_realizability_typed` in `core/realizability.py` instead substitutes a fresh, descriptive, valid identifier (`_classifier_eq_1`) in place of each comparison, and classifies that fresh name into Strix's required `--ins`/`--outs` lists based on the source variable's own Input/Output role (an `Internal`-role variable, or one derived from a comparison on one, defaults to the input side -- a documented simplification, correct for every `Internal` variable in this project's real FRET data so far, since each is derived purely from an Input).
- **SPIN** needed no formula-text change at all (its parser already accepts the raw comparison) -- the actual bug was that this project's own Promela model generator (`_promela_model` in `equivalence_check.py`) declared every free variable as `bool` regardless of its real type, silently collapsing a typed variable's range to true/false. It now declares a Promela `int` ranging nondeterministically over the literal values actually compared against that variable in the formula, plus one sentinel value standing in for "anything else" -- sound without needing to know the variable's true domain, and far smaller than defaulting to an arbitrary wide range.

A formula using something none of this covers (compound arithmetic combining multiple variables, e.g. `distance + 1 > 3`) still can't be made sense of this way; `extract_typed_comparisons` reports any variable still referenced outside a simple comparison as "leftover", and all three integrations report one clear, upfront error for it rather than guessing.

### A real, confirmed SPIN soundness bug this surfaced (not hypothetical)

Fixing the type-domain issue above led directly to a second, more serious bug, reproduced with a real formula from this project's own `tests/fixtures/sRobotFRETfile.json`, not a contrived example: **SPIN's never claim is evaluated against the Promela-compiler's own default initial values** (0 for `int`, `false` for `bool`) **as the very first state** -- and if that one fixed combination doesn't happen to satisfy any of the never claim's initial guards, `pan`'s search gets permanently stuck at depth 0 with zero transitions taken, which it reports as `"errors: 0"`, silently misread by this project as "tautology" -- not because the check passed, but because nothing was ever actually explored. This reproduced even for two entirely unrelated plain boolean propositions (`(G a) <-> (G b)`, wrongly reported equivalent), and no single fixed starting combination is safe for every formula -- a formula built from negated atoms needs the opposite starting point from one built from bare atoms, confirmed by constructing both.

`_check_tautology_spin` now tries two complementary starting-value combinations for every free variable, and only trusts a `"tautology"` verdict from a run that actually explored past the initial state (`depth reached > 0` in `pan`'s own output) -- a found counterexample from *either* run is trusted immediately, since finding one is proof on its own. If every combination tried gets stuck at depth 0, it reports a clear `"error"` rather than ever silently guessing "tautology" again. Separately, `_is_trivial_tautology()` fast-paths the single most common case this project hits -- checking an unsplit formula against an exact textual copy of itself -- without invoking any tool at all, which both sidesteps this ambiguity entirely for that case and is a meaningful performance win (used by all three of nuXmv/Spot/SPIN, not just SPIN).

Two smaller SPIN syntax issues were found and fixed alongside this: `spin -f` needs `&&`/`||`, not the single `&`/`|` this project's formulas otherwise use everywhere else (a bare `!(x & y)` happening to parse was misleading -- it isn't reliable once combined with a temporal operator like `[]`/`<>` immediately to its left); and Promela's `=` is assignment, not equality, a syntax error inside a compound boolean guard expression (only `==` is valid there) -- `_check_tautology_spin` rewrites just the known comparisons to `==` in the generated never-claim text specifically, leaving this project's own model-generation code (where `=` is a genuine assignment) untouched.

### Internal (derived) variables weren't substituted for Spot/SPIN/Strix either (found via review, fixed)

nuXmv and Kind2 both correctly substitute an `Internal`-role variable's defining expression (e.g. FRET's `dgt_3 := distance_to_target > 3`) via a real `DEFINE`/Lustre ghost variable -- `dgt_3` is checked as *exactly* that derived value, never as anything else. Spot, SPIN, and Strix had no equivalent at all: `dgt_3` was treated as an *independent* free proposition, with nothing tying it back to the variable it's derived from. Confirmed as a real, live bug, not hypothetical, using the exact case the existing nuXmv test (`test_nuxmv_substitutes_internal_variable_via_define`) already gets right:

```
(G dgt_3) <-> (G (distance_to_target > 3))   -- a genuine tautology, by dgt_3's own definition

nuXmv:  tautology        (correct)
Spot:   not_tautology    (wrong -- fixed)
SPIN:   not_tautology    (wrong -- fixed)
```

**Fixed for Spot and SPIN**: `equivalence_check.py`'s new `_substitute_internal_variables()` replaces every Internal variable's bare name with its parenthesized defining expression before either tool sees the formula (repeated to a fixed point, in case one Internal variable is ever defined in terms of another) -- both tools then see the real expression directly, the same thing nuXmv's `DEFINE` already encodes.

**Strix has the same underlying problem, but can't be fixed the same way**: substituting the expression just produces *another* independent fresh proposition (via the typed-comparison abstraction above), not a solution, since Strix still has no way to know two Internal variables might be related -- e.g. `far := distance > 7` and `near := distance <= 7` are logical complements, but Strix's environment can still pick both `far` and `near` true at once, an impossible combination. Confirmed by hand: this produces a spurious `UNREALIZABLE` verdict for a specification that genuinely is realizable (confirmed via Kind2, which has no such gap). Properly fixing this needs real mutual-exclusivity inference between arbitrary comparisons/derived variables -- out of scope here, the same "comparable in size to the Kind2 integration" effort flagged when this project first scoped the typed-variable work. What *is* fixed: `check_realizability_typed`'s existing abstraction-artifact caveat (see below) previously only fired for raw `variable OP literal` text; it now also fires whenever a bare Internal-variable identifier was referenced, so this failure mode is at least honestly flagged instead of presented as a confident final verdict.

## Ogma's known limitation (stage 5)

**Ogma/Copilot only understands past-time LTL.** This pipeline only ever feeds it the **pt** form (`monitor_export.py` builds every `Specification` from `req.pt_formula`, never `ft_formula`) -- not a style choice, but the only form Copilot's generated code can actually express a property in. Everything below is about what happens if a *future-time* formula reaches Ogma anyway (e.g. from code outside this pipeline's normal flow, since nothing enforces this at the API boundary): Ogma (as installed, `ogma-cli` 1.16.0) still can't actually turn a **future-time** formula with a *nested* temporal operator — `G (x -> F y)`, one of the most common LTL patterns — into a working monitor, but the failure mode changed with the 1.15.0 → 1.16.0 upgrade, and is worse, not better:

- **Before (1.15.0):** `ogma ros` itself rejected the formula immediately, with a (misleadingly worded) `cannot open input specification file` error. `generate_ros2_monitor` caught that specific message and raised a clear, actionable error right there in the GUI.
- **Now (1.16.0):** `ogma ros` accepts the formula and reports success -- `generate_ros2_monitor` returns normally, and the GUI shows "Generated monitor package" -- but the `Copilot.hs` it wrote is ill-typed Haskell (confirmed by hand: both an unbounded `G (x -> F y)` and a bounded `G (x -> F[0,5] y)` produce an `always`/`eventually` call missing required arguments) and fails at the `runhaskell Copilot.hs` compile step from "Using the generated monitor" below, with a GHC type error that gives no hint the root cause is a nested operator. The failure moved later in the workflow and got harder to diagnose, not fixed.

Since this pipeline always stays on the pt side, the question that actually matters is whether *nested past-time* operators work -- and they genuinely do. Confirmed by hand, not assumed: `(H (x -> (O y)))`, `(H (y S x))`, `(H (x -> (Y y)))`, a doubly-nested `(H ((O x) -> (O y)))`, and the real nested pattern from a genuine FRET export (`LPC_REACH_HOVER_13` in `LPC_full_reqts_and_vars.json`: `(H ((H (! x)) -> (O[0,12] (Z FALSE))))`) all pass through `ogma ros`, compile cleanly via `runhaskell Copilot.hs`, and build successfully with `colcon build`. Copilot's `PTLTL` library (`alwaysBeen`/`eventuallyPrev`/`since`/`previous`) handles nesting correctly where its future-time `MTL` library (`always`/`eventually`) does not.

`ogma.py`'s `cannot open input specification file` detection is harmless but no longer fires for the future-time case under 1.16.0 -- there's currently no code-level workaround catching it earlier. This only matters if something outside this pipeline's normal flow feeds Ogma a future-time formula directly; the GUI itself never does.

## Kind2 integration details

`KIND2_PATH` env var override, same lookup convention as the other tools. `core/kind2_check.py` checks realizability via Kind2's **contract realizability** analysis (`kind2 -json --enable CONTRACTCK <file>`) -- the same mechanism FRET's own built-in realizability checker already uses (confirmed against this machine's own `~/Desktop/M30-RB_RV_FrameWork/fret/FRETex/sRobotNoChildClass_OP/sRobotNoChildRealizability.json`, which records `"solver": "kind2"`), so this isn't an arbitrary tool choice -- it's the same backend FRET's own ecosystem already trusts for this exact question, just invoked directly on the requirement(s) involved in a given split rather than FRET's whole-project analysis.

A few things confirmed empirically while building this integration, not assumed:
- Kind2 only accepts **Lustre** as input, not a raw LTL formula on the command line (unlike every other tool here) -- `kind2_check.py` generates a minimal Lustre file per check: an `imported` node (no body, matching the "does some implementation exist" realizability question) whose inputs/outputs mirror the FRET variables' Input/Output roles, with each requirement as a `guarantee` (or `assume`, for one marked as an environment assumption -- see "Assumptions vs. guarantees" below) inside a `(*@contract ... *)` block.
- **Kind2 has no built-in past-time operator.** FRET's own `CoCoSpecCode` export field (e.g. `H(((classifier = 1) => ...))`) suggests one should exist, but that's a syntax from CoCoSpec, an older/separate FRET-adjacent dialect -- plain `H` is an undefined identifier to Kind2 v3.0.0. Since FRET's pt formulas always take the shape `(H (...))` -- a single H wrapping an otherwise-propositional body (the same shape Ogma's own parser requires) -- `_strip_top_level_h` extracts that body and `_build_lustre_contract` compiles `H (body)` by hand into a Lustre ghost variable recurring on `pre`: `var h: bool = (body) and (true -> pre h);`. Nested or multiple top-level H's per formula aren't supported; such formulas are reported as skipped rather than mistranslated.
- **Lustre's `->` is not LTL implication** -- it's the temporal "followed by"/init operator. Translating our formulas' `->` (implication) to Lustre's `=>` (also implication) rather than leaving it as `->` is essential and easy to get backwards; `<->` must be translated before `->` since it contains `->` as a substring, or it gets corrupted into something else entirely. `_translate_propositional` handles the ordering.
- Kind2's `-json` output is a flat, time-ordered event stream, not nested -- a `"realizabilityCheck"` event's context (the contract realizability verdict we want, vs. a separate "is the environment/assumptions satisfiable" check Kind2 always also runs) has to be tracked positionally against the preceding `"analysisStart"` event, not read off the object itself.
- Exit codes follow Kind2's own documented convention (0 = realizable, 40 = unrealizable, 30 = undetermined) -- `check_realizability_kind2` parses the JSON regardless of exit code rather than branching on it first, which is simpler and doesn't need to special-case three different "successful run" exit codes.

## Assumptions vs. guarantees

FRET's export has no structural field distinguishing an environment assumption (a constraint the
system benefits from but doesn't have to enforce itself) from a system guarantee -- only a naming
convention seen in real exports (e.g. `classifier_assumption`, `dtt_assumption` in the sRobot
fixture). Early on, stage 3 ANDed every requirement in as a guarantee uniformly, which produced a
real, confirmed false-"unrealizable" result from Kind2: guaranteeing something like "classifier is
in {0,1,2}" is unrealizable by construction once `classifier` is an input the system doesn't
control -- not a genuine synthesis failure, just a modeling artifact of not having assume/guarantee
as a choice. Fixed by giving `FretRequirement` an `is_assumption` flag (seeded by the naming
heuristic above, correctable via a checkbox on stage 1) that both tools now honor: Strix checks
`(assumptions) -> (guarantees)` instead of flat conjunction (the standard LTL assume-guarantee
encoding), and Kind2 gets the assumption formulas as `assume` contract items instead of
`guarantee`. Confirmed against the sRobot fixture: Kind2 flips from unrealizable to realizable
once `classifier_assumption`/`dtt_assumption` are marked as assumptions.

Strix still reports `UNREALIZABLE` on that same fixture even after this fix (confirmed this isn't
a regression -- it reported the same under the old flat-conjunction encoding too), and this one
*was* investigated further: it traces back to the typed-comparison abstraction from "Typed/
arithmetic FRET variables" below. That abstraction gives Strix something parseable, but it's
lossy -- it drops real relationships the original int/enum-typed comparisons had, like mutual
exclusivity between `classifier = 0`/`= 1`/`= 2`, or a derived variable's correlation with the
real variable it comes from (`dgt_7`/`dgt_3`, both derived from `distance_to_target`, are
abstracted into two *independent* fresh booleans with no link between them, even though
`distance_to_target > 7` implies `distance_to_target > 3`). Confirmed by hand -- splicing either
of those constraints back into the abstracted formula as extra conjuncts can flip a real
`UNREALIZABLE` verdict to `REALIZABLE` on this exact fixture. Neither one, nor a one-at-a-time
removal of each of the 11 guarantees, fully explains the sRobot fixture's `UNREALIZABLE` result on
its own, so the precise combination responsible there remains unresolved -- but the general
mechanism is real and demonstrated, not speculative.

This only ever hands the *environment* side (input-bucketed propositions) combinations it
wouldn't really have, which gives it strictly more power than the real adversary -- so a
`REALIZABLE` verdict from Strix stays sound (a strategy that wins against a harder,
over-approximated environment also wins against the real one), but `UNREALIZABLE` is not reliable
whenever the formula involves typed comparisons: it may just be an artifact of this missing
correlation, not a genuine synthesis failure. `check_realizability_typed` now appends a caveat to
any `UNREALIZABLE` result that went through this abstraction, saying exactly that. Kind2 has no
equivalent gap here, since it models these variables with their real int/enum types natively
rather than abstracting them into fresh booleans -- which is why, for formulas like this, a
Kind2 `REALIZABLE` carries more weight than a Strix `UNREALIZABLE` disagreeing with it.
