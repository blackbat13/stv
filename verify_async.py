"""Command-line generation and verification of STV models."""

import argparse
import re
import sys
import time
from pathlib import Path

from stv.comparing_strats import StrategyComparer
from stv.models.asynchronous.bisimulation import check_bisimulation_files
from stv.models.asynchronous.dot_graph import (global_model_dot, local_model_dot, strategy_outcome,
                                              synchronous_model_dot)
from stv.models.asynchronous.parser import AssumptionParser, NewGlobalModelParser
from stv.models.synchronous.bridge_model import BridgeModel
from stv.models.synchronous.castle_model import CastleModel
from stv.models.synchronous.tian_ji_model import TianJiModel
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


def _write_dot_files(parser, directory, files, overwrite):
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not overwrite:
            for path, _ in files:
                if path.exists() or path.is_symlink():
                    raise FileExistsError("DOT file already exists: %s (use --overwrite)" % path)
        for path, contents in files:
            with path.open("w" if overwrite else "x", encoding="utf-8") as output:
                output.write(contents)
            print("DOT: %s" % path)
    except OSError as exc:
        parser.error(str(exc))


def _synchronous_model(parser, args):
    required = {
        "tianji": ("horses",),
        "castles": ("castle_sizes", "castle_life"),
        "bridge": ("cards_available", "end_cards", "hand"),
    }
    all_parameters = ("horses", "castle_sizes", "castle_life", "cards_available", "end_cards", "hand")
    for parameter in all_parameters:
        option = "--" + parameter.replace("_", "-")
        value = getattr(args, parameter)
        if parameter in required[args.synchronous] and value is None:
            parser.error("%s requires %s" % (args.synchronous, option))
        if parameter not in required[args.synchronous] and value is not None:
            parser.error("%s is not valid for %s" % (option, args.synchronous))

    if args.synchronous == "tianji":
        if args.horses < 1:
            parser.error("--horses must be positive")
        return TianJiModel(args.horses), "<<TianJi>> F win"
    if args.synchronous == "castles":
        if any(value < 1 for value in args.castle_sizes + args.castle_life):
            parser.error("--castle-sizes and --castle-life must contain positive integers")
        return CastleModel(args.castle_sizes, args.castle_life), "<<c0>> F defeated_2"

    if not 1 <= args.cards_available <= 13 or not 1 <= args.end_cards <= args.cards_available:
        parser.error("--cards-available must be 1..13 and --end-cards must be 1..cards-available")
    if len(args.hand) != 4:
        parser.error("--hand must be provided exactly four times")
    try:
        hands = [[int(card) for card in hand.split(",")] for hand in args.hand]
    except ValueError:
        parser.error("--hand must contain comma-separated card numbers")
    cards = [card for hand in hands for card in hand]
    allowed = {rank * 10 + suit for rank in range(15 - args.cards_available, 15)
               for suit in range(1, 5)}
    if (any(len(hand) != args.end_cards for hand in hands)
            or len(set(cards)) != len(cards) or not set(cards) <= allowed):
        parser.error("hands must contain --end-cards distinct, available cards per player")
    first_state = {"hands": hands, "history": []}
    return BridgeModel(args.cards_available, args.end_cards, first_state), "<<N>> F win"


def _run_synchronous(parser, args):
    if args.specification is not None:
        parser.error("--synchronous cannot be combined with a specification")
    if args.reduce or args.reduction_var or args.generate_assumptions is not None or args.check_bisimulation is not None:
        parser.error("--synchronous cannot be combined with asynchronous modes or reduction")
    if args.algorithm and not args.verify:
        parser.error("--algorithm requires --verify")
    model, formula = _synchronous_model(parser, args)
    start = time.perf_counter()
    model.generate()
    print("Formula: %s" % formula)
    print("Generation: unreduced; states: %d; transitions: %d; time: %.6fs" %
          (len(model.states), model.model.no_transitions, time.perf_counter() - start))

    algorithm = args.algorithm or "fixpoint"
    strategy = None
    goals = model.get_model_winning_states()
    if not args.verify:
        print("Verification: skipped")
    elif algorithm == "fixpoint":
        results = []
        for perfect in (True, False):
            atl = model.model.to_atl_perfect() if perfect else model.model.to_atl_imperfect()
            start = time.process_time()
            winning = atl.minimum_formula_many_agents([0], goals)
            results.append(0 in winning)
            print("%s approximation (%s information): %s; time: %.6fs" %
                  ("Upper" if perfect else "Lower", "perfect" if perfect else "imperfect",
                   results[-1], time.process_time() - start))
            if not perfect and results[-1]:
                strategy = atl.strategy
        if results[1] and not results[0]:
            raise RuntimeError("inconsistent approximation results: lower is true but upper is false")
        print("Verdict: %s" % ("true" if results[1] else "false" if not results[0] else "inconclusive"))
    else:
        comparer = StrategyComparer(model.model, model.get_actions()[0])
        start = time.process_time()
        result, strategy = comparer.domino_dfs(0, goals, [0], comparer.basic_h)
        print("Domino DFS: %s; time: %.6fs" % (result, time.process_time() - start))
        if result:
            print("Strategy (state: action):")
            for state, actions in enumerate(strategy):
                if actions is not None:
                    print("  %d: %s" % (state, actions[0]))
        else:
            strategy = None

    highlighted = set()
    if strategy is not None:
        try:
            highlighted = strategy_outcome(model, strategy, 0, goals, TemporalOperator.F)
        except ValueError as exc:
            if algorithm == "domino":
                raise RuntimeError("Domino DFS produced an invalid strategy: %s" % exc) from exc
            print("Warning: fixpoint strategy could not be highlighted: %s" % exc, file=sys.stderr)
    directory = Path(args.dot_dir)
    path = directory / (args.synchronous + "-GlobalModel.dot")
    _write_dot_files(parser, directory,
                     [(path, synchronous_model_dot(model, args.synchronous, highlighted))], args.overwrite)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate DOT graphs and optionally verify an asynchronous or synchronous model."
    )
    parser.add_argument("specification", nargs="?", help="path to the asynchronous model specification")
    parser.add_argument("--synchronous", choices=("tianji", "castles", "bridge"),
                        help="generate a built-in synchronous model instead of reading a specification")
    parser.add_argument("--horses", type=int, help="number of horses per player (tianji)")
    parser.add_argument("--castle-sizes", type=int, nargs=3, metavar=("C0", "C1", "C2"),
                        help="number of agents at each castle (castles)")
    parser.add_argument("--castle-life", type=int, nargs=3, metavar=("C0", "C1", "C2"),
                        help="initial life of each castle (castles)")
    parser.add_argument("--cards-available", type=int, help="number of card ranks available (bridge)")
    parser.add_argument("--end-cards", type=int, help="number of cards per player (bridge)")
    parser.add_argument("--hand", action="append", metavar="CARDS",
                        help="comma-separated card numbers for a player; repeat four times (bridge)")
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

    if args.synchronous:
        return _run_synchronous(parser, args)
    if args.specification is None:
        parser.error("a specification or --synchronous is required")
    if any(getattr(args, name) is not None for name in
           ("horses", "castle_sizes", "castle_life", "cards_available", "end_cards", "hand")):
        parser.error("synchronous model parameters require --synchronous")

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
    _write_dot_files(parser, dot_dir, files, args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
