import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stv.models.asynchronous.parser import AssumptionParser, NewGlobalModelParser

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "stv" / "models" / "asynchronous" / "specs" / "assumption" / "TrainsAssumption.stv"

SPEC = """
Group 1:
Agent A:
LOCAL: [a]
INTERFACE: [b]
INITIAL: [a:=0]
init q0
go: q0 [a==0 && (b==1 || a>=0)] -> q1 [a:=1]

FORMULA: <<A>><>a==1

Group 2:
Agent B:
LOCAL: [b]
INTERFACE: [a]
INITIAL: [b:=1]
init q0
go: q0 [!(a==0 && b==1) || c==2] -> q1 [b:=2, c:=3]
"""


class AssumptionParserTests(unittest.TestCase):
    def test_other_groups_are_abstracted(self):
        specs = dict(AssumptionParser.generate(AssumptionParser().parseString(SPEC)))
        self.assertEqual(set(specs), {"global", "assumption-1"})
        abstracted = specs["assumption-1"]
        self.assertIn("go: q0 [a == 0 && (b == 1 || a >= 0)] -> q1 [a:=1]", abstracted)
        self.assertIn("go: q0 -> q1", abstracted)
        self.assertIn("INITIAL: [b:=1]", abstracted)
        self.assertIn("INTERFACE: [b]", abstracted)
        self.assertNotIn("c:=3", abstracted)
        for text in specs.values():
            NewGlobalModelParser().parseFromString(text)

    def test_guard_abstraction_keeps_visible_comparisons_and_negations(self):
        spec = SPEC.replace("go: q0 [!(a==0 && b==1) || c==2]", "go: q0 [!(a==0 && c==1) || a!=3]")
        abstracted = dict(AssumptionParser.generate(AssumptionParser().parseString(spec)))["assumption-1"]
        self.assertIn("go: q0 -> q1", abstracted.split("Agent B:")[1])
        spec = SPEC.replace("go: q0 [!(a==0 && b==1) || c==2]", "go: q0 [!(a==0 && a==1)]")
        abstracted = dict(AssumptionParser.generate(AssumptionParser().parseString(spec)))["assumption-1"]
        self.assertIn("[a != 0 || a != 1]", abstracted)

    def test_group_models_use_variable_synchronized_asynchronous_semantics(self):
        for semantics in (None, "asynchronous-actions", "asynchronous-variables"):
            spec = (("SEMANTICS: %s\n" % semantics) if semantics else "") + SPEC
            specs = dict(AssumptionParser.generate(AssumptionParser().parseString(spec)))
            with self.subTest(semantics=semantics):
                self.assertTrue(all(
                    text.startswith("SEMANTICS: asynchronous-variables")
                    for text in specs.values()
                ))
                self.assertTrue(all(
                    NewGlobalModelParser().parseFromString(text).semantics == "synchronous"
                    for text in specs.values()
                ))

    def test_invalid_specifications(self):
        invalid_interface = SPEC.replace("INTERFACE: [a]", "INTERFACE: [a]\n")
        invalid_interface = invalid_interface.replace("[b:=2, c:=3]", "[a:=2, b:=2]")
        for text in (
            "SEMANTICS: other\n" + SPEC,
            "Agent A:\ninit q0\nFORMULA: <<A>><>x==1",
            SPEC.replace("<<A>>", "<<B>>"),
            SPEC.replace("INTERFACE: [b]\n", ""),
            SPEC.replace("INTERFACE: [b]", "INTERFACE: [missing]"),
            invalid_interface,
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                AssumptionParser().parseString(text)

    def test_cli_generates_verifiable_files(self):
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, str(ROOT / "verify_async.py"), str(EXAMPLE),
                       "--generate-assumptions", directory]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            names = sorted(path.name for path in Path(directory).iterdir())
            self.assertEqual(names, ["TrainsAssumption-assumption-1.stv", "TrainsAssumption-assumption-2.stv",
                                     "TrainsAssumption-global.stv"])
            again = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(again.returncode, 0)
            verified = subprocess.run([sys.executable, str(ROOT / "verify_async.py"),
                                       str(Path(directory) / names[0]), "--verify", "--dot-dir", directory],
                                      capture_output=True, text=True)
            self.assertIn("Verdict: true", verified.stdout)


if __name__ == "__main__":
    unittest.main()
