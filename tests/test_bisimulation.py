import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stv.models.asynchronous.bisimulation import check_bisimulation, parse_state_mapping
from stv.models.asynchronous.parser import NewGlobalModelParser

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "stv" / "models" / "asynchronous" / "specs" / "bisimulation"
MAPPING = (SPECS / "trains_mapping.txt").read_text()


def generate(text):
    model = NewGlobalModelParser().parseFromString(text)
    model.generate()
    return model


class BisimulationTests(unittest.TestCase):
    def setUp(self):
        self.first = generate((SPECS / "trains.stv").read_text())
        self.second = generate((SPECS / "trains_renamed.stv").read_text())

    def test_renamed_model_is_bisimilar(self):
        self.assertEqual(check_bisimulation(self.first, self.second, MAPPING), (True, True))

    def test_extra_behaviour_breaks_one_direction(self):
        extra = (SPECS / "trains_renamed.stv").read_text().replace(
            "return_1:", "skip: idle [Train1_pos==1] -> idle\nreturn_1:")
        self.assertEqual(check_bisimulation(self.first, generate(extra), MAPPING), (True, False))

    def test_mapping_uses_names_and_pairs_equal_variables_only(self):
        mapping = parse_state_mapping("* -> Controller=open\nController=red -> Controller=closed",
                                      self.first, self.second)
        for state in self.first.states:
            for other in mapping[state.id]:
                self.assertEqual(state.props, self.second.states[other].props)

    def test_invalid_mappings(self):
        for text in ("Foo=1 -> *", "Controller=purple -> *", "Controller=green", "Controller=green -> Controller=open",
                     "Train1_pos=x -> *"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_state_mapping(text, self.first, self.second)

    def test_cli(self):
        command = [sys.executable, str(ROOT / "verify_async.py"), str(SPECS / "trains.stv"),
                   "--check-bisimulation", str(SPECS / "trains_renamed.stv"), str(SPECS / "trains_mapping.txt")]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("A-bisimilar: True", result.stdout)


if __name__ == "__main__":
    unittest.main()
