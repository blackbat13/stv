"""Command-line verification of named-local-action asynchronous models."""

import argparse
import re
import sys
import time
from pathlib import Path

from stv.comparing_strats import StrategyComparer
from stv.models.asynchronous.bisimulation import check_bisimulation_files
from stv.models.asynchronous.dot_graph import global_model_dot, local_model_dot, strategy_outcome
from stv.models.asynchronous.parser import AssumptionParser, NewGlobalModelParser
from stv.parsers import FormulaParser, TemporalOperator
from stv.parsers.formula_parser import SimpleExpression


def _formula_variables(expression):
    if isinstance(expression, SimpleExpression):
        return _formula_variables(expression.left) | _formula_variables(expression.right)
    if isinstance(expression, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", expression):
        return {expression}
    return set()


def _generate_assumptions(parser, args):
    if args.verify or args.reduce or args.reduction_var or args.global_only or args.algorithm:
        parser.error("--generate-assumptions cannot be combined with verification or reduction options")
    try:
        files = list(AssumptionParser().generate(AssumptionParser().parseFile(args.specification)))
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    directory = Path(args.generate_assumptions)
    stem = Path(args.specification).stem
    try:
        directory.mkdir(parents=True, exist_ok=True)
        paths = [directory / ("%s-%s.stv" % (stem, name)) for name, _ in files]
        if not args.overwrite:
            for path in paths:
                if path.exists() or path.is_symlink():
                    raise FileExistsError("specification already exists: %s (use --overwrite)" % path)
        for path, (_, contents) in zip(paths, files):
            with path.open("w" if args.overwrite else "x", encoding="utf-8") as output:
                output.write(contents)
            print("Specification: %s" % path)
    except OSError as exc:
        parser.error(str(exc))
    return 0


def _check_bisimulation(parser, args):
    if (args.verify or args.reduce or args.reduction_var or args.global_only or args.algorithm
            or args.generate_assumptions is not None):
        parser.error("--check-bisimulation cannot be combined with other modes or options")
    try:
        forward, backward = check_bisimulation_files(args.specification, *args.check_bisimulation)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    print("First to second model: %s" % forward)
    print("Second to first model: %s" % backward)
    print("A-bisimilar: %s" % (forward and backward))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate DOT graphs and optionally verify an asynchronous model."
    )
    parser.add_argument("specification", help="path to the model specification")
    parser.add_argument("--verify", action="store_true", help="run verification after generation")
    parser.add_argument("--algorithm", choices=("domino", "fixpoint"),
                        help="verification algorithm (requires --verify; default: fixpoint)")
    parser.add_argument("--reduce", action="store_true",
                        help="generate a partial-order-reduced model")
    parser.add_argument("--reduction-var", action="append", default=[], metavar="NAME",
                        help="variable to preserve during reduction; repeat for each variable")
    parser.add_argument("--dot-dir", default=".", metavar="DIRECTORY",
                        help="directory for DOT files (default: current directory)")
    parser.add_argument("--global-only", action="store_true",
                        help="write only the global model DOT file")
    parser.add_argument("--overwrite", action="store_true",
                        help="overwrite existing DOT files")
    parser.add_argument("--generate-assumptions", metavar="DIRECTORY",
                        help="treat the specification as an assumption specification (agents divided "
                             "into Groups) and write one model specification per group, plus the "
                             "global model, to DIRECTORY; nothing is verified")
    parser.add_argument("--check-bisimulation", nargs=2, metavar=("SECOND_SPECIFICATION", "MAPPING"),
                        help="check A-bisimulation between the specification and SECOND_SPECIFICATION, "
                             "where A is the first agent of the formulas and MAPPING relates states "
                             "of the first model to states of the second (format in the README)")
    args = parser.parse_args(argv)

    if args.check_bisimulation is not None:
        return _check_bisimulation(parser, args)

    if args.generate_assumptions is not None:
        return _generate_assumptions(parser, args)

    if args.algorithm and not args.verify:
        parser.error("--algorithm requires --verify")
    if args.reduction_var and not args.reduce:
        parser.error("--reduction-var requires --reduce")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) for name in args.reduction_var):
        parser.error("--reduction-var must be an identifier")

    try:
        model = NewGlobalModelParser().parse(args.specification)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))

    formula = FormulaParser().parseAtlFormula(model.formula)
    if args.verify and len(formula.agents) != 1:
        parser.error("verification currently supports only single-agent coalitions")
    if args.verify and args.algorithm == "domino" and formula.temporalOperator != TemporalOperator.F:
        parser.error("Domino DFS supports only reachability (<>) formulas")
    if args.reduce:
        missing = _formula_variables(formula.expression) - set(args.reduction_var)
        if missing:
            parser.error("--reduction-var must include every formula variable: %s"
                         % ", ".join(sorted(missing)))
        model.reduction_variables = args.reduction_var

    if args.reduce and model.semantics != "asynchronous":
        parser.error("--reduce supports only SEMANTICS: asynchronous-actions")

    start = time.perf_counter()
    model.generate(reduction=args.reduce)
    elapsed = time.perf_counter() - start
    print("Formula: %s" % model.formula)
    print("Generation: %s; states: %d; transitions: %d; time: %.6fs" %
          ("reduced (experimental)" if args.reduce else "unreduced",
           model.states_count, model.transitions_count, elapsed))

    algorithm = args.algorithm or "fixpoint"
    strategy = None
    highlighted = set()
    if not args.verify:
        print("Verification: skipped")
    elif algorithm == "fixpoint":
        upper = model.verify_approximation(True)
        lower = model.verify_approximation(False)
        print("Upper approximation (perfect information): %s; time: %.6fs" % upper[:2])
        print("Lower approximation (imperfect information): %s; time: %.6fs" % lower[:2])
        if lower[0] and not upper[0]:
            raise RuntimeError("inconsistent approximation results: lower is true but upper is false")
        verdict = "true" if lower[0] else "false" if not upper[0] else "inconclusive"
        print("Verdict: %s" % verdict)
        if lower[0]:
            strategy = lower[3]
    else:
        agent_id = model.get_agent()
        comparer = StrategyComparer(model.model, model.get_actions()[agent_id])
        start = time.process_time()
        result, strategy = comparer.domino_dfs(0, set(model.get_formula_winning_states()),
                                               [agent_id], comparer.basic_h)
        print("Domino DFS: %s; time: %.6fs" % (result, time.process_time() - start))
        if result:
            print("Strategy (state: action):")
            for state, actions in enumerate(strategy):
                if actions is not None:
                    print("  %d: %s" % (state, actions[0]))
        else:
            strategy = None

    if strategy is not None:
        try:
            highlighted = strategy_outcome(model, strategy, model.get_agent(),
                                           set(model.get_formula_winning_states()),
                                           formula.temporalOperator)
        except ValueError as exc:
            if algorithm == "domino":
                raise RuntimeError("Domino DFS produced an invalid strategy: %s" % exc) from exc
            print("Warning: fixpoint strategy could not be highlighted: %s" % exc, file=sys.stderr)

    dot_dir = Path(args.dot_dir)
    prefix = Path(args.specification).stem
    files = [(dot_dir / (prefix + "-GlobalModel.dot"), global_model_dot(model, highlighted))]
    if not args.global_only:
        files.extend((dot_dir / (prefix + "-LocalModel_" + local.agent_name + ".dot"),
                      local_model_dot(local)) for local in model.local_models)
    try:
        dot_dir.mkdir(parents=True, exist_ok=True)
        if not args.overwrite:
            for path, _ in files:
                if path.exists() or path.is_symlink():
                    raise FileExistsError("DOT file already exists: %s (use --overwrite)" % path)
        for path, contents in files:
            with path.open("w" if args.overwrite else "x", encoding="utf-8") as output:
                output.write(contents)
            print("DOT: %s" % path)
    except OSError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
