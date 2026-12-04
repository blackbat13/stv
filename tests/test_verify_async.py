import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from stv.comparing_strats import StrategyComparer
from stv.models import SimpleModel
from stv.models.asynchronous.dot_graph import strategy_outcome
from stv.models.asynchronous.parser import NewGlobalModelParser
from stv.parsers import TemporalOperator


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
SHARED_CHOICES = """
Agent A:
LOCAL: [x]
PERSISTENT: [x]
INITIAL: [x:=0]
init q0
shared[2] first[choose]: q0 -> q1 [x:=1]
shared[2] second[choose]: q0 -> q1 [x:=1]
Agent B:
init q0
shared[2] first[left]: q0 -> q1
shared[2] second[right]: q0 -> q1
FORMULA: <<A>><>x==1
"""


class VerifyAsyncTests(unittest.TestCase):
    def run_cli(self, text, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.stv"
            path.write_text(text, encoding="utf-8")
            result = subprocess.run([sys.executable, str(CLI), str(path),
                                     "--dot-dir", directory, *args],
                                    text=True, capture_output=True, cwd=ROOT, timeout=30)
            result.dot_files = {file.name: file.read_text(encoding="utf-8")
                                for file in Path(directory).glob("*.dot")}
            return result

    def test_algorithms_with_and_without_reduction(self):
        for reduction in ((), ("--reduce", "--reduction-var", "x")):
            for algorithm in ("fixpoint", "domino"):
                with self.subTest(reduction=reduction, algorithm=algorithm):
                    result = self.run_cli(REACHABLE, "--verify", "--algorithm", algorithm, *reduction)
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
                result = self.run_cli(loop, "--verify", "--algorithm", "domino", *reduction)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Domino DFS: False", result.stdout)
                self.assertNotIn("Strategy (state: action)", result.stdout)

    def test_terminal_initial_state(self):
        for goal, expected in (("1==1", "True"), ("1==2", "False")):
            for algorithm in ("fixpoint", "domino"):
                with self.subTest(goal=goal, algorithm=algorithm):
                    result = self.run_cli("Agent A: init q0 FORMULA: <<A>><>" + goal,
                                          "--verify", "--algorithm", algorithm)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if algorithm == "fixpoint":
                        self.assertIn("Upper approximation (perfect information): " + expected, result.stdout)
                        self.assertIn("Lower approximation (imperfect information): " + expected, result.stdout)
                    else:
                        self.assertIn("Domino DFS: " + expected, result.stdout)

    def test_fixpoint_reports_inconclusive_safety_approximation(self):
        spec = REACHABLE.replace("INITIAL: [x:=0]", "INITIAL: [x:=1]")
        spec = spec.replace("<>x==1", "[]x==1")
        result = self.run_cli(spec, "--verify", "--algorithm", "fixpoint", "--reduce", "--reduction-var", "x")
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
            (REACHABLE.replace("<>x==1", "[]x==1"), ("--verify", "--algorithm", "domino"),
             "Domino DFS supports only reachability"),
            (REACHABLE.replace("<<A>>", "<<A,B>>"), (), "formula references an unknown agent"),
            (REACHABLE.replace("FORMULA:", "Agent B: init q0\nFORMULA:")
             .replace("<<A>>", "<<A,B>>"), ("--verify",), "only single-agent coalitions"),
            (REACHABLE, ("--algorithm", "domino"), "--algorithm requires --verify"),
        )
        for text, args, expected in cases:
            with self.subTest(args=args, expected=expected):
                result = self.run_cli(text, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)

    def test_generation_outputs_models_without_verification(self):
        result = self.run_cli(SHARED_CHOICES)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Verification: skipped", result.stdout)
        self.assertNotIn("approximation", result.stdout)
        self.assertEqual(set(result.dot_files), {"model-GlobalModel.dot",
                                                "model-LocalModel_A.dot", "model-LocalModel_B.dot"})
        global_dot = result.dot_files["model-GlobalModel.dot"]
        self.assertIn('digraph "A||B"', global_dot)
        self.assertIn('label="GlobalModel of A||B"', global_dot)
        self.assertIn('fillcolor="#eeeeee"', global_dot)
        self.assertIn('fontname="Roboto"', global_dot)
        self.assertIn('label="{{q0,q0|0}', global_dot)
        self.assertIn("x=0", global_dot)
        self.assertIn('label="first,first", color="blue"', global_dot)
        self.assertIn('label="second,second", color="blue"', global_dot)
        self.assertNotIn('color="red"', global_dot)
        local_dot = result.dot_files["model-LocalModel_A.dot"]
        self.assertIn('label="LocalModel of A"', local_dot)
        self.assertIn('label="{{q0|0}}"', local_dot)
        self.assertIn('label="first", color="blue"', local_dot)

    def test_global_only_and_strategy_highlighting(self):
        for algorithm in ("domino", "fixpoint"):
            with self.subTest(algorithm=algorithm):
                result = self.run_cli(SHARED_CHOICES, "--verify", "--algorithm", algorithm, "--global-only")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(set(result.dot_files), {"model-GlobalModel.dot"})
                graph = result.dot_files["model-GlobalModel.dot"]
                self.assertIn('label="first,first", color="red"', graph)
                self.assertIn('label="second,second", color="red"', graph)

    def test_global_only_generation_skips_verification(self):
        result = self.run_cli(SHARED_CHOICES, "--global-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(result.dot_files), {"model-GlobalModel.dot"})
        self.assertIn("Verification: skipped", result.stdout)
        self.assertNotIn('color="red"', result.dot_files["model-GlobalModel.dot"])

    def test_failed_verification_keeps_shared_edges_blue(self):
        result = self.run_cli(SHARED_CHOICES.replace("<>x==1", "<>x==2"),
                              "--verify", "--algorithm", "domino")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Domino DFS: False", result.stdout)
        graph = result.dot_files["model-GlobalModel.dot"]
        self.assertIn('label="first,first", color="blue"', graph)
        self.assertNotIn('color="red"', graph)

    def test_generation_allows_multi_agent_coalition_and_private_alias(self):
        spec = REACHABLE.replace("go:", "go[local_choice]:")
        spec = spec.replace("FORMULA:", "Agent B: init q0\nFORMULA:").replace("<<A>>", "<<A,B>>")
        result = self.run_cli(spec)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('label="go"]', result.dot_files["model-LocalModel_A.dot"])
        self.assertIn('label="go"]', result.dot_files["model-GlobalModel.dot"])
        self.assertNotIn("__private__", result.dot_files["model-GlobalModel.dot"])

    def test_invalid_candidate_strategy_is_not_highlighted(self):
        graph = SimpleModel(1)
        graph.states = [{}, {}]
        graph.add_transition(0, 1, ["go"])
        graph.add_transition(1, 0, ["go"])
        graph.add_epistemic_class(0, {0})
        graph.add_epistemic_class(0, {1})
        model = SimpleNamespace(model=graph)
        strategy = [["go"], ["go"]]
        self.assertEqual(strategy_outcome(model, strategy, 0, {1}, TemporalOperator.F), {(0, 0)})
        self.assertEqual(strategy_outcome(model, strategy, 0, {1}, TemporalOperator.GF), {(0, 0), (1, 0)})
        for temporal in (TemporalOperator.G, TemporalOperator.FG):
            with self.subTest(temporal=temporal), self.assertRaises(ValueError):
                strategy_outcome(model, strategy, 0, {1}, temporal)
        with self.assertRaises(ValueError):
            strategy_outcome(model, strategy, 0, set(), TemporalOperator.F)

    def test_existing_dot_requires_explicit_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.stv"
            path.write_text(REACHABLE, encoding="utf-8")
            output = Path(directory) / "model-GlobalModel.dot"
            output.write_text("existing", encoding="utf-8")
            command = [sys.executable, str(CLI), str(path), "--dot-dir", directory]
            result = subprocess.run(command, text=True, capture_output=True, cwd=ROOT, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("use --overwrite", result.stderr)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing")
            self.assertFalse((Path(directory) / "model-LocalModel_A.dot").exists())
            result = subprocess.run(command + ["--overwrite"], text=True, capture_output=True,
                                    cwd=ROOT, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("digraph", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
