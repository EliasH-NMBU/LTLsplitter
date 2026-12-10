# LTLsplitter

A desktop tool for splitting LTL requirements into smaller, independent parts and turning them into ROS 2 runtime monitors.

It imports a [NASA FRET](https://github.com/NASA-SW-VnV/fret) export (or an `.smv` file), lets an LLM propose a split of a requirement, checks with three model checkers that the split means the same as the original, checks that the whole system is still realizable, and exports monitors through NASA's [Ogma](https://github.com/nasa/ogma) for [Copilot](https://github.com/Copilot-Language/copilot).

**Linux only**: Ogma, Strix, Spot, SPIN and Kind2 are Linux tools ([why](docs/pipeline-design-research.md)).

## The five pages

| Page | What it does | Tools |
|---|---|---|
| **1. Import & Split** | Import a file, pick a requirement, let the LLM suggest and perform a split. A **Split strength** slider (−2 skeptical … 0 default … +2 ambitious) sets how eagerly it splits. Also edit requirements and variables, write new ones in natural language, and mark requirements as environment assumptions. | Anthropic API |
| **2. Decomposition Validation** | Checks that the parts together equal the original (*soundness*) and that no single part already does (*semantic spread*). A failure can be sent back to the LLM for another try. When SPIN finds a run on which two formulas disagree, a button shows that counterexample step by step, and which formula holds on it. | nuXmv, Spot, SPIN |
| **3. Realizability Check** | Checks that the whole system (every requirement, with splits replacing their originals) can be satisfied for any input. Assumptions constrain the environment instead of the system. | Strix, Kind2 |
| **4. ROS 2 Topics** | Set the ROS 2 topic each variable is read from (default `/<variable_name>`). Internal variables are computed, so they get none. | |
| **5. Ogma/Copilot Export** | Group variables by hand, **Auto Sort** places each requirement in the group that covers all its variables, then export each group as its own ROS 2 monitor package. | Ogma |

![Import page with the UV robot FRET file loaded](docs/screenshots/02_import_loaded.png)
![A requirement split into two sub-formulas](docs/screenshots/04_split_suggestion.png)

The screenshots show a run on [`tests/fixtures/UVAgricultureRobot/sRobotFRETfile.json`](tests/fixtures/UVAgricultureRobot/sRobotFRETfile.json). More are in [docs/screenshots/](docs/screenshots/).

### Saving

- **Splits and edits** are saved to a **copy** of the imported file in the use case's data folder; the original is never modified. The first save asks for a name, and later saves go into the same copy.
- **Sub-formulas** are stored as requirements with `parent_reqid` set to the original, FRET's own convention for child requirements, plus an `ltlsplit_part` marker. FRET's own child requirements (e.g. FUN26 → CONT33 in the Ventilator) are ordinary requirements here: listed next to their parent, never replaced by a split of it, and never validated as its decomposition.
- **Evaluation data**: each **Validate Decomposition** on a split requirement appends a row to `data/<use case>/decomposition_evaluations.csv` with:
  - the requirement and sub-requirement ids, and the split strength used;
  - the complexity scores below for the original and the parts;
  - each tool's soundness and semantic-spread result (PASS / FAIL / ERROR);
  - how long it took: the whole validation, and each tool's soundness and semantic-spread checks, in seconds, plus each tool's timeout and which checks hit it. Page 2 sets a timeout per model checker (default 120 s): a hard limit on one check, i.e. one tool on one formula. A split into n parts runs 1 + n checks per tool, so a tool takes at most (1 + n) × its timeout, and the page shows these maxima for the selected split. **Stop** cancels a running validation.
  - **Run checks in parallel** (on by default) runs every check side by side, one per CPU thread, each still with its full timeout. Checks that share the CPU can take longer than they would alone, so the `parallel_checks` column records how many ran at once (1 = one after another). Turn it off for timings comparable with earlier one-at-a-time runs.

### Complexity scores

| Score | Meaning | Where |
|---|---|---|
| Operator score | operators + 0.5 × distinct variables, for pt and ft | CSV |
| AST size | nodes in the formula's syntax tree, for pt and ft | Page 1, CSV |
| Temporal depth | deepest nesting of temporal operators, for pt and ft | same |
| Spot size and class | Spot's node count and safety/guarantee/… class, ft only | same |

## Which LTL form each tool gets

FRET gives every requirement a past-time form (**pt**: `H`, `O`, `S`, `Y`) and a future-time form (**ft**: `G`, `F`, `X`, `U`). Each tool gets the form it can parse:

| Tool | Form | Why |
|---|---|---|
| nuXmv | pt | Supports past-time operators |
| Spot, SPIN, Strix | ft | Parse future-time LTL only |
| Kind2 | pt | `H (…)` is compiled by hand into a Lustre ghost variable |
| Ogma/Copilot | **pt only** | Copilot has no working future-time support for nested operators |

The LLM produces both forms for each sub-formula, as FRET does. The details are in [docs/tool-notes.md](docs/tool-notes.md).

## Known limitations

- **Spot, SPIN and Strix treat each typed comparison (`x > 3`) as an opaque boolean.**
  - **Strix:** an `UNREALIZABLE` result involving typed variables can be an artifact of this, and the app says so. Kind2 uses the real types, so trust Kind2's answer when the two disagree.
  - **All three:** formulas that do arithmetic across variables (`x + 1 > 3`) are rejected with a clear error.
- **Ogma accepts nested future-time formulas but generates Haskell that doesn't compile.** The app only ever sends pt formulas, which work.
- **Kind2 needs a single `H (…)` wrapping the whole formula**, the shape FRET always produces; anything else is reported as skipped.

The background for each is in [docs/tool-notes.md](docs/tool-notes.md).

## Install and run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ltlsplitter            # or: python -m ltlsplitter.app
pytest                 # run the tests
```

To make a standalone binary at `dist/ltlsplitter`, run `pip install -e ".[build]" && pyinstaller ltlsplitter.spec`. It bundles Python and its dependencies but not the external tools below.

The LLM features need an Anthropic API key, entered on page 1.

### External tools

Each tool is found through its environment variable, then `PATH`, then `~/.local/bin/`.

| Tool | Used on | Env var | Install |
|---|---|---|---|
| nuXmv | page 2 | `NUXMV_PATH` | binary, see below |
| Spot (`ltlfilt`) | page 2, complexity | `SPOT_LTLFILT_PATH` | build from source, see below |
| SPIN | page 2 | `SPIN_PATH` | `sudo apt install spin gcc` |
| Strix | page 3 | `STRIX_PATH` | binary, see below |
| Kind2 | page 3 | `KIND2_PATH` | binary, see below |
| Ogma | page 5 | `OGMA_PATH` | `cabal`, see below |

**nuXmv and Strix**: verify each archive against its published checksums.

```bash
T=~/.local/share/ltlsplitter-tools; mkdir -p $T ~/.local/bin
curl -LO https://nuxmv.fbk.eu/downloads/2.2.0/nuXmv-2.2.0-linux64.tar.xz
tar -xf nuXmv-2.2.0-linux64.tar.xz -C $T
ln -sf $T/nuXmv-2.2.0-linux64/usr/local/bin/nuXmv ~/.local/bin/nuXmv
curl -LO https://github.com/meyerphi/strix/releases/download/21.0.0/strix-21.0.0-1-x86_64-linux.tar.gz
tar -xf strix-21.0.0-1-x86_64-linux.tar.gz -C $T
ln -sf $T/strix ~/.local/bin/strix

# nuXmv needs three old libraries from its own archive. Don't use its nuXmv.sh wrapper:
# it also loads an old libc and breaks subprocesses. The app picks this folder up by itself.
SHIM=$T/nuxmv-libshim; BUNDLED=$T/nuXmv-2.2.0-linux64/usr/local/lib/x86_64-linux-gnu
mkdir -p $SHIM
for lib in libxml2.so.2 libicuuc.so.70 libicudata.so.70; do ln -sf $BUNDLED/$lib $SHIM/$lib; done
```

**Spot**: Ubuntu 26.04 has no package for it, so build it from source (about 10 minutes, no sudo needed).

```bash
wget http://www.lre.epita.fr/dload/spot/spot-2.16.tar.gz
tar xf spot-2.16.tar.gz && cd spot-2.16
./configure --prefix="$HOME/.local" --disable-python --disable-static
make -j"$(nproc)" && make install
```

**Kind2**:

```bash
wget https://github.com/kind2-mc/kind2/releases/download/v3.0.0/kind2-v3.0.0-linux-x86_64.tar.gz
tar xf kind2-v3.0.0-linux-x86_64.tar.gz && mv kind2 ~/.local/bin/kind2
```

**Ogma**: the longest install. `g++` is needed by a dependency, and its error message doesn't say so.

```bash
sudo apt install -y ghc cabal-install z3 libz3-dev zlib1g-dev libbz2-dev libexpat1-dev g++
cabal update
cabal install --lib copilot copilot-core copilot-c99 copilot-language \
    copilot-theorem copilot-libraries copilot-interpreter copilot-prettyprinter
cabal install ogma-cli:ogma
```

## Using the generated monitor

Page 5 produces a ROS 2 source package in `<output_dir>/copilot`. To build and run it:

```bash
cd <output_dir>/copilot/src && runhaskell Copilot.hs && cd -   # Copilot spec -> C99
cd <output_dir>
source /opt/ros/<distro>/setup.bash
colcon build --packages-select copilot && source install/setup.bash
ros2 run copilot copilot
```

- **Inputs:** the monitor subscribes to one topic per variable, set on page 4 (default `/<variable_name>`), and re-checks every property on each message.
- **Violations:** each one publishes an empty message on `copilot/handler<RequirementId>`. Each sub-formula of a split gets its own topic, so you can see exactly which part failed.
- **Extras:** Ogma also writes a `Dockerfile` and a `test_requirements` scaffold package. Neither is needed.
