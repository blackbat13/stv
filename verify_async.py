"""Command-line verification of named-local-action asynchronous models."""

import argparse
import re
import time

from stv.comparing_strats import StrategyComparer
from stv.models.asynchronous.parser import NewGlobalModelParser
from stv.parsers import FormulaParser, TemporalOperator
from stv.parsers.formula_parser import SimpleExpression


def _formula_variables(expression):
    if isinstance(expression, SimpleExpression):
        return _formula_variables(expression.left) | _formula_variables(expression.right)
    if isinstance(expression, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", expression):
        return {expression}
    return set()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify an asynchronous model in the named-local-action format."
    )
    parser.add_argument("specification", help="path to the model specification")
    parser.add_argument("--algorithm", choices=("domino", "fixpoint"), default="fixpoint",
                        help="verification algorithm (default: fixpoint)")
    parser.add_argument("--reduce", action="store_true",
                        help="generate a partial-order-reduced model")
    parser.add_argument("--reduction-var", action="append", default=[], metavar="NAME",
                        help="variable to preserve during reduction; repeat for each variable")
    args = parser.parse_args(argv)

    if args.reduction_var and not args.reduce:
        parser.error("--reduction-var requires --reduce")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) for name in args.reduction_var):
        parser.error("--reduction-var must be an identifier")

    try:
        model = NewGlobalModelParser().parse(args.specification)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))

    formula = FormulaParser().parseAtlFormula(model.formula)
    if len(formula.agents) != 1:
        parser.error("verification currently supports only single-agent coalitions")
    if args.algorithm == "domino" and formula.temporalOperator != TemporalOperator.F:
        parser.error("Domino DFS supports only reachability (<>) formulas")
    if args.reduce:
        missing = _formula_variables(formula.expression) - set(args.reduction_var)
        if missing:
            parser.error("--reduction-var must include every formula variable: %s"
                         % ", ".join(sorted(missing)))
        model.reduction_variables = args.reduction_var

    start = time.perf_counter()
    model.generate(reduction=args.reduce)
    elapsed = time.perf_counter() - start
    print("Formula: %s" % model.formula)
    print("Generation: %s; states: %d; transitions: %d; time: %.6fs" %
          ("reduced (experimental)" if args.reduce else "unreduced",
           model.states_count, model.transitions_count, elapsed))

    if args.algorithm == "fixpoint":
        upper = model.verify_approximation(True)
        lower = model.verify_approximation(False)
        print("Upper approximation (perfect information): %s; time: %.6fs" % upper[:2])
        print("Lower approximation (imperfect information): %s; time: %.6fs" % lower[:2])
        if lower[0] and not upper[0]:
            raise RuntimeError("inconsistent approximation results: lower is true but upper is false")
        verdict = "true" if lower[0] else "false" if not upper[0] else "inconclusive"
        print("Verdict: %s" % verdict)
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
