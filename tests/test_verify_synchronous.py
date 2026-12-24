import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "verify_async.py"
MODELS = (
    ("tianji", ("--horses", "2"), "<<TianJi>> F win", "False"),
    ("castles", ("--castle-sizes", "1", "1", "1", "--castle-life", "1", "1", "1"),
     "<<c0>> F defeated_2", "False"),
    ("bridge", ("--cards-available", "1", "--end-cards", "1",
                "--hand", "144", "--hand", "143", "--hand", "142", "--hand", "141"),
     "<<N>> F win", "True"),
)


class VerifySynchronousTests(unittest.TestCase):
    def run_cli(self, directory, *args):
        return subprocess.run([sys.executable, str(CLI), "--dot-dir", str(directory), *args],
                              text=True, capture_output=True, cwd=ROOT, timeout=30)

    def test_generation_and_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            for name, parameters, formula, expected in MODELS:
                for algorithm in (None, "fixpoint", "domino"):
                    with self.subTest(model=name, algorithm=algorithm):
                        options = () if algorithm is None else ("--verify", "--algorithm", algorithm)
                        result = self.run_cli(directory, "--synchronous", name, *parameters,
                                              *options, "--overwrite")
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn("Formula: " + formula, result.stdout)
                        if algorithm == "fixpoint":
                            self.assertIn("Upper approximation (perfect information): " + expected, result.stdout)
                            self.assertIn("Lower approximation (imperfect information): " + expected, result.stdout)
                        elif algorithm == "domino":
                            self.assertIn("Domino DFS: " + expected, result.stdout)
                        else:
                            self.assertIn("Verification: skipped", result.stdout)
                        dot = (Path(directory) / (name + "-GlobalModel.dot")).read_text(encoding="utf-8")
                        self.assertIn('digraph "' + name + '"', dot)
                        self.assertIn('"0"[label=', dot)
                        self.assertIn('"0"->', dot)
                        self.assertEqual('color="red"' in dot, algorithm is not None and expected == "True")
            self.assertEqual(len(list(Path(directory).glob("*.dot"))), 3)

    def test_invalid_parameters_and_incompatible_options(self):
        cases = (
            (("--synchronous", "tianji"), "requires --horses"),
            (("--synchronous", "tianji", "--horses", "0"), "--horses must be positive"),
            (("--synchronous", "tianji", "--horses", "1", "--end-cards", "1"), "not valid for tianji"),
            (("--synchronous", "castles", "--castle-sizes", "1", "1", "1",
              "--castle-life", "0", "1", "1"), "positive integers"),
            (("--synchronous", "bridge", "--cards-available", "1", "--end-cards", "1",
              "--hand", "144"), "exactly four times"),
            (("--synchronous", "bridge", "--cards-available", "1", "--end-cards", "1",
              "--hand", "144", "--hand", "144", "--hand", "142", "--hand", "141"), "distinct"),
            (("--synchronous", "tianji", "--horses", "1", "--reduce"), "asynchronous modes or reduction"),
            (("--synchronous", "tianji", "--horses", "1", "--algorithm", "domino"), "requires --verify"),
            (("--synchronous", "tianji", "--horses", "1", "model.stv"), "cannot be combined with a specification"),
            (("model.stv", "--horses", "1"), "parameters require --synchronous"),
        )
        with tempfile.TemporaryDirectory() as directory:
            for args, message in cases:
                with self.subTest(args=args):
                    result = self.run_cli(directory, *args)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(list(Path(directory).glob("*.dot")))

    def test_tianji_three_horses_finds_strategy_when_approximation_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            args = ("--synchronous", "tianji", "--horses", "3", "--verify")
            fixpoint = self.run_cli(directory, *args)
            self.assertEqual(fixpoint.returncode, 0, fixpoint.stderr)
            self.assertIn("Upper approximation (perfect information): True", fixpoint.stdout)
            self.assertIn("Lower approximation (imperfect information): False", fixpoint.stdout)
            self.assertIn("Verdict: inconclusive", fixpoint.stdout)
            domino = self.run_cli(directory, *args, "--algorithm", "domino", "--overwrite")
            self.assertEqual(domino.returncode, 0, domino.stderr)
            self.assertIn("Domino DFS: True", domino.stdout)
            self.assertIn('color="red"', (Path(directory) / "tianji-GlobalModel.dot").read_text())

    def test_existing_dot_requires_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tianji-GlobalModel.dot"
            path.write_text("existing", encoding="utf-8")
            args = ("--synchronous", "tianji", "--horses", "1")
            result = self.run_cli(directory, *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("use --overwrite", result.stderr)
            self.assertEqual(path.read_text(encoding="utf-8"), "existing")
            result = self.run_cli(directory, *args, "--overwrite")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('digraph "tianji"', path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
