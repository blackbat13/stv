import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stv.comparing_strats import StrategyComparer
from stv.models import SimpleModel
from stv.models.asynchronous.parser import NewGlobalModelParser


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "verify_async.py"
REACHABLE = """
Agent A:
LOCAL: [x]
PERSISTENT: [x]
INITIAL: [x:=0]
init q0
go: q0 -> q1 [x:=1]
stay: q1 -> q1
FORMULA: <<A>><>x==1
"""
REPEATED_SHARED = """
Agent A:
init q0
shared[2] sync[choose]: q0 -> q1
shared[2] sync[choose]: q1 -> q2
Agent B:
init q0
shared[2] sync[accept]: q0 -> q1
shared[2] sync[accept]: q1 -> q2
FORMULA: <<A>><>1==1
"""


class VerifyAsyncTests(unittest.TestCase):
    def run_cli(self, text, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.stv"
            path.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, str(CLI), str(path), *args],
                                  text=True, capture_output=True, cwd=ROOT, timeout=30)

    def test_algorithms_with_and_without_reduction(self):
        for reduction in ((), ("--reduce", "--reduction-var", "x")):
            for algorithm in ("fixpoint", "domino"):
                with self.subTest(reduction=reduction, algorithm=algorithm):
                    result = self.run_cli(REACHABLE, "--algorithm", algorithm, *reduction)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if algorithm == "fixpoint":
                        self.assertIn("Upper approximation (perfect information): True", result.stdout)
                        self.assertIn("Lower approximation (imperfect information): True", result.stdout)
                        self.assertIn("Verdict: true", result.stdout)
                    else:
                        self.assertIn("Domino DFS: True", result.stdout)
                        self.assertIn("0: go", result.stdout)

    def test_domino_rejects_nonwinning_cycle(self):
        loop = REACHABLE.replace("go: q0 -> q1 [x:=1]", "go: q0 -> q0")
        for reduction in ((), ("--reduce", "--reduction-var", "x")):
            with self.subTest(reduction=reduction):
                result = self.run_cli(loop, "--algorithm", "domino", *reduction)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Domino DFS: False", result.stdout)
                self.assertNotIn("Strategy (state: action)", result.stdout)

    def test_terminal_initial_state(self):
        for goal, expected in (("1==1", "True"), ("1==2", "False")):
            for algorithm in ("fixpoint", "domino"):
                with self.subTest(goal=goal, algorithm=algorithm):
                    result = self.run_cli("Agent A: init q0 FORMULA: <<A>><>" + goal,
                                          "--algorithm", algorithm)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if algorithm == "fixpoint":
                        self.assertIn("Upper approximation (perfect information): " + expected, result.stdout)
                        self.assertIn("Lower approximation (imperfect information): " + expected, result.stdout)
                    else:
                        self.assertIn("Domino DFS: " + expected, result.stdout)

    def test_fixpoint_reports_inconclusive_safety_approximation(self):
        spec = REACHABLE.replace("INITIAL: [x:=0]", "INITIAL: [x:=1]")
        spec = spec.replace("<>x==1", "[]x==1")
        result = self.run_cli(spec, "--algorithm", "fixpoint", "--reduce", "--reduction-var", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Upper approximation (perfect information): True", result.stdout)
        self.assertIn("Lower approximation (imperfect information): False", result.stdout)
        self.assertIn("Verdict: inconclusive", result.stdout)

    def test_reduction_uses_current_shared_transitions(self):
        model = NewGlobalModelParser().parseFromString(REPEATED_SHARED)
        model.generate(reduction=True)
        self.assertEqual([state["Local States"] for state in model.model.states],
                         [[0, 0], [1, 1], [2, 2]])

    def test_domino_explores_all_states_in_an_epistemic_class(self):
        for bad_cycle in (False, True):
            with self.subTest(bad_cycle=bad_cycle):
                model = SimpleModel(1)
                model.states = [{} for _ in range(4)]
                model.add_transition(0, 1, ["go"])
                model.add_transition(0, 2, ["go"])
                model.add_transition(1, 3, ["finish"])
                model.add_transition(2, 2 if bad_cycle else 3, ["finish"])
                model.add_transition(3, 3, ["stay"])
                for states in ({0}, {1, 2}, {3}):
                    model.add_epistemic_class(0, states)
                comparer = StrategyComparer(model, ["go", "finish", "stay"])
                result, _ = comparer.domino_dfs(0, {3}, [0], comparer.basic_h)
                self.assertEqual(result, not bad_cycle)

    def test_domino_can_reach_an_already_verified_epistemic_state(self):
        model = SimpleModel(1)
        model.states = [{} for _ in range(4)]
        for source, target in ((0, 1), (0, 2), (1, 3), (2, 1), (2, 3), (3, 3)):
            model.add_transition(source, target, ["go"])
        for states in ({0}, {1, 2}, {3}):
            model.add_epistemic_class(0, states)
        comparer = StrategyComparer(model, ["go"])
        result, _ = comparer.domino_dfs(0, {3}, [0], comparer.basic_h)
        self.assertTrue(result)

    def test_invalid_options_and_formula_are_reported(self):
        cases = (
            (REACHABLE, ("--reduction-var", "x"), "--reduction-var requires --reduce"),
            (REACHABLE, ("--reduce",), "include every formula variable: x"),
            (REACHABLE.replace("<>x==1", "[]x==1"), ("--algorithm", "domino"),
             "Domino DFS supports only reachability"),
            (REACHABLE.replace("<<A>>", "<<A,B>>"), (), "formula references an unknown agent"),
            (REACHABLE.replace("FORMULA:", "Agent B: init q0\nFORMULA:")
             .replace("<<A>>", "<<A,B>>"), (), "only single-agent coalitions"),
        )
        for text, args, expected in cases:
            with self.subTest(args=args, expected=expected):
                result = self.run_cli(text, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)


if __name__ == "__main__":
    unittest.main()
