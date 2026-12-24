> [!WARNING]
> This project is no longer maintained.
> Please check the new version of the tool at [https://github.com/blackbat13/stv_v2](https://github.com/blackbat13/stv_v2)

# STV - StraTegic Verifier

#### Collection of algorithms for verification of ATLir (and ATLIr) models

## Currently implemented models
Currently there are several models implemented in the tool. 
It is also possible to define other models using simple input language.

Available built-in synchronous models: Bridge, Castles, and Tian Ji.
Asynchronous models can be supplied as specifications.

## Other models
To create some of the models used in a various experiments, other model-checker tools were used.
Here is the list of created models.

Tamarin:
+ Prêt à Voter voting system
+ TMN protocol

UPPAAL:
+ Prêt à Voter voting system
+ vVote voting system

## Implemented algorithms
+ Fixpoint approximation (http://www.ifaamas.org/Proceedings/aamas2017/pdfs/p1241.pdf)
+ DominoDFS (http://www.ifaamas.org/Proceedings/aamas2019/pdfs/p197.pdf)
+ Strategy Logic with Simple Goals

## Requirements
+ Python 3.7 minimum
+ All libraries from requirements.txt

## Usage

```
pip install -r requirements.txt
```

### Built-in synchronous models

Select a generated model instead of providing a specification. For example:

```sh
python verify_async.py --synchronous tianji --horses 2 --verify
python verify_async.py --synchronous castles --castle-sizes 1 1 1 --castle-life 1 1 1 --verify
python verify_async.py --synchronous bridge --cards-available 1 --end-cards 1 --hand 144 --hand 143 --hand 142 --hand 141 --verify
```

Tian Ji requires a positive number of horses per player. Castles requires three
positive agent counts and three positive life values, ordered by castle. The
formula `<<c0>> F defeated_2` controls the first agent (ID 0) and targets the
third castle. Tian Ji verifies `<<TianJi>> F win` (agent 0). Bridge verifies
`<<N>> F win` (agent 0 controls North and South). All formulas use each model's
hardcoded winning-state function.

For Bridge, `--cards-available` is the number of ranks, from 1 to 13, starting
with ace (14), then king (13), and so on. `--end-cards` is the number of cards
per player, no greater than the number of ranks. Provide four `--hand` values in
North, East, South, West order; each is a comma-separated list of distinct
numeric cards. A card is `rank * 10 + suit`, with suits 4, 3, 2, 1 for spades,
hearts, diamonds, clubs. The model generates all possible allocations of the
given East/West cards; verification starts from state 0, the supplied deal.

The options `--verify`, `--algorithm`, `--dot-dir`, and `--overwrite` work as
described below. Each synchronous model writes only `<model>-GlobalModel.dot`;
there are no separate local models. State labels include the generated state
values and edges show joint actions. Validated strategy edges reachable from
state 0 are red. Verification starts at state 0, including for Bridge's
multiple initial deals. Reduction and assumption/bisimulation modes apply only
to asynchronous specifications.

### Asynchronous model generation and verification

The standalone CLI reads the named-local-action format described below. By
default it generates the global model and writes DOT files without verifying:

```sh
python verify_async.py new_input_format/Voters2Candidates2.stv --dot-dir graphs
python verify_async.py new_input_format/Voters2Candidates2.stv --global-only --dot-dir graphs --overwrite
python verify_async.py new_input_format/Voters2Candidates2.stv --verify --algorithm fixpoint --dot-dir graphs --overwrite
python verify_async.py new_input_format/Voters2Candidates2.stv --verify --algorithm domino --reduce \
    --reduction-var Voter1_vote --reduction-var Voter1_give --dot-dir graphs --overwrite
```

Options:

| Option | Meaning |
| --- | --- |
| `--verify` | Run verification after model generation; otherwise verification is skipped. |
| `--algorithm {fixpoint,domino}` | Select the verification algorithm; requires `--verify` and defaults to `fixpoint`. |
| `--reduce` | Generate an experimental partial-order-reduced global model. |
| `--reduction-var NAME` | Preserve a variable during reduction; repeat for each relevant variable, including every formula variable. Requires `--reduce`. |
| `--dot-dir DIRECTORY` | Write DOT files to this directory, creating it if needed; defaults to the current directory. |
| `--global-only` | Write only the global DOT file, not the local model files. |
| `--overwrite` | Replace existing DOT files; otherwise an existing file is reported as an error. |
| `-h`, `--help` | Show command-line help. |

For input `example.stv`, the output files are `example-GlobalModel.dot` and
`example-LocalModel_AGENT.dot` for each agent. `--global-only` does not remove
local DOT files from earlier runs. Global record labels show the
local control states, global state ID, and variable values. Local graphs show
the existing local control states and transitions; unlike the newer tool, this
version does not expand local states by their variable valuations. Shared
transitions are blue, other transitions black, and edges reachable under a
found strategy are red. For reachability, highlighting stops at goal states.
Edge labels use global transition names; strategy actions use local names.

`fixpoint` reports the perfect-information upper bound and
imperfect-information lower bound; if they disagree, the verdict is
inconclusive. Its lower-bound strategy is highlighted only if the returned
strategy passes an outcome check; otherwise a warning is printed. `domino`
synthesizes a strategy for a single-agent reachability (`<>`) formula and
prints its action at each assigned state; `*` is the existing model's
non-participation action. Both verification modes currently accept only
single-agent coalitions.

The reduced result depends on the selected variables and the reduction
implementation; it is not a general guarantee of equivalence to the full model.

### Assumption-guarantee reasoning

`--generate-assumptions DIRECTORY` treats the specification as an *assumption
specification*: a model in the named-local-action format whose agents are divided
into groups with `Group <name>:` headers. A group may contain a `FORMULA` whose
coalition names only agents of that group (see
`stv/models/asynchronous/specs/assumption/TrainsAssumption.stv`). Nothing is verified; the command writes
ordinary model specifications that can be verified separately:

```sh
python3 verify_async.py stv/models/asynchronous/specs/assumption/TrainsAssumption.stv --generate-assumptions out
python3 verify_async.py out/TrainsAssumption-assumption-1.stv --verify
```

An optional top-level `SEMANTICS: asynchronous-actions|asynchronous-variables` line
is accepted in assumption and ordinary model specifications. All specifications
generated by the assumption parser, including the global model, use
`asynchronous-variables`, which synchronizes agents over variables, not only over
shared actions. This mode cannot be combined with `--reduce`.

Every agent in an `asynchronous-variables` model must declare `INTERFACE: [...]`
(use an empty list when it has no interface variables). Each listed variable must
be declared `LOCAL` by another agent, and the declaring agent cannot update it.
Ordinary models cannot use `INTERFACE` declarations with `asynchronous-actions`.
Assumption specifications must provide an `INTERFACE` list for every agent because
all their generated models use `asynchronous-variables`, regardless of the source
specification's optional `SEMANTICS` setting.

- `<name>-global.stv`: all agents with the first group formula, using the
  `asynchronous-variables` semantics.
- `<name>-assumption-<group>.stv`: one per group with a formula, always with
  `SEMANTICS: asynchronous-variables`. The group's agents
  are unchanged; agents of other groups are abstracted. Each group sees its agents'
  `LOCAL` variables, the variables they read in guards or update, and the formula
  variables. For all other agents, comparisons over unseen variables are treated
  as true in guards (negations are pushed down so this only adds behaviour), and
  updates and `LOCAL`/`PERSISTENT`/`INITIAL` entries for unseen variables are dropped.

Existing files are not overwritten unless `--overwrite` is given.

### Checking A-bisimulation

```sh
python3 verify_async.py first.stv --check-bisimulation second.stv mapping.txt
```

Both models are generated according to their own `SEMANTICS` and checked with
`SimpleModel.check_bisimulation`; `A` is the first agent of the models' formulas
(it must be the same agent, in the same position, in both). That check works in one
direction, so it is run from the first model to the second and, with the mapping
inverted, from the second to the first. The output reports both directions and
`A-bisimilar: True` only if both succeed.

The mapping file has one rule per line (`#` starts a comment):

```
<state pattern of first model> -> <state pattern of second model>
```

A pattern is `*` (all states) or comma-separated `name=value` terms, where `name` is
an agent (its local state) or a variable (its integer value). A rule relates every
matching state of the first model to every matching state of the second, but only
pairs with identical variable values, since states that disagree on a variable are
never bisimilar. Every state of both models must end up related to some state of
the other, and a pattern matching no state is an error. Example
(`stv/models/asynchronous/specs/bisimulation/`), where the second model renames the
controller states:

```
# trains_mapping.txt
Controller=green -> Controller=open
Controller=red   -> Controller=closed
```

```sh
python3 verify_async.py specs/bisimulation/trains.stv \
    --check-bisimulation specs/bisimulation/trains_renamed.stv specs/bisimulation/trains_mapping.txt
```

### Packaging as one Python file

Build a zipapp using Python's standard library:

```sh
python3 build_zipapp.py
# Or choose a different output path:
python3 build_zipapp.py /path/to/stv.pyz
```

The default output is `stv.pyz` in the current directory. The script does not
overwrite an existing file. Copy the archive to a system with a compatible
Python 3 interpreter and run it with a separate specification file:

```sh
python3 stv.pyz model.stv --verify --algorithm domino --dot-dir graphs
```

The archive includes the CLI and project Python modules, but not
example specifications, Python itself, or Graphviz. Graphviz is only needed to
render the generated DOT files, not to create them.

### Named-local-action asynchronous format

Use `NewGlobalModelParser().parse(path)` (or `parseFromString(text)`) from
`stv.models.asynchronous.parser` to read the format illustrated in
`new_input_format/Voters2Candidates2.stv`. `shared[n] global[local]`
synchronizes on `global` and exposes `local` as the agent's strategy action;
omitting `[local]` uses the global name. Private transitions can also specify
a local name. Agent `PERSISTENT` and `INITIAL` declarations are combined into
the global state. If no agent declares `PERSISTENT`, all variables (from `LOCAL`,
`INITIAL` and transition updates) are persistent; if any agent declares it, only
the declared variables persist.

The parser targets the existing non-probabilistic `GlobalModel`, not all
features in the newer grammar. It accepts integer assignments, variable copies,
self-relative integer increments and decrements in transitions, guards
using integer comparisons, `+`, `-`, `*`, `&&`, `||` and `!`, and ATL formulas
with a nonempty coalition, `<>` or `[]`, and Boolean combinations of `==`,
`!=`, or `>` comparisons with integer literals (including negative integers).
It rejects unsupported constructs, including probabilities, epistemic operators,
other arithmetic assignments, and multiple formula goals. Shared participant
counts must match their declarations, and a shared action must have the same
local name across an agent's states. Multiple transitions for the same shared
action and source state are allowed, but at most one may have a true guard in
any reachable state; overlapping enabled alternatives cause a generation error.

## Graphical Interface

There is also a graphical interface for the tool available.
As the tool itself, it's also a work in progress, so right now it supports only part of the models and algorithms.

### Desktop version

https://github.com/blackbat13/stv-ui

### Web version

http://stv.cs-htiew.com

## Credits

Lead Developer - Damian Kurpiewski (@blackbat13)

Additional features - Witold Pazderski, Yan Kim

## License

MIT License

Copyright (c) 2017 Damian Kurpiewski

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.