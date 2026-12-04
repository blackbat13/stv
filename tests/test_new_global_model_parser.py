import unittest
from pathlib import Path

from stv.models.asynchronous.parser import NewGlobalModelParser


EXAMPLE = Path(__file__).resolve().parents[1] / "new_input_format" / "Voters2Candidates2.stv"

MODEL = """
Agent A:
LOCAL: [x]
PERSISTENT: [x]
INITIAL: [x:=0]
init q0
shared[2] first[choose]: q0 [x+1==1] -> q1 [x:=1]
shared[2] second[choose]: q0 -> q2 [x:=2]

Agent B:
init q0
shared[2] first[left]: q0 -> q1
shared[2] second[right]: q0 -> q2

FORMULA: <<A>><>x==1
"""


class NewGlobalModelParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = NewGlobalModelParser()

    def test_example_generates_and_evaluates_formula(self):
        model = self.parser.parse(EXAMPLE)
        self.assertEqual([agent.agent_name for agent in model.local_models],
                         ["Voter1", "Voter2", "Coercer1"])
        model.generate()
        self.assertGreater(model.states_count, 1)
        self.assertTrue(model.get_formula_winning_states())
        self.assertTrue(any(
            transition.actions == ["pn_Voter1", "*", "pun_Voter1"]
            for transitions in model.model.graph for transition in transitions
        ))
        self.assertTrue(any(
            transition.actions == ["pn_Voter1", "*", "npun_Voter1"]
            for transitions in model.model.graph for transition in transitions
        ))

    def test_variables_persist_by_default_only_without_persistent_declaration(self):
        spec = """
Agent A:
LOCAL: [x, y]
INITIAL: [x:=0, y:=0]
init q0
a: q0 -> q0 [x:=1]
b: q0 -> q0 [y:=1]
FORMULA: <<A>><>x==1
"""
        persistent_x = spec.replace("INITIAL", "PERSISTENT: [x]\nINITIAL")
        for text, expected in ((spec, {"x": 1, "y": 0}), (persistent_x, {"x": 1})):
            model = self.parser.parseFromString(text)
            model.generate()
            self.assertIn(expected, [dict(state.props) for state in model._states])

    def test_shared_local_names_and_formula(self):
        model = self.parser.parseFromString(MODEL)
        model.generate()
        self.assertEqual(model.states_count, 3)
        edges = model.model.graph[0]
        self.assertEqual({tuple(edge.actions) for edge in edges},
                         {("choose", "left"), ("choose", "right")})
        winning = model.get_formula_winning_states()
        self.assertEqual(len(winning), 1)
        self.assertEqual(model.model.states[winning[0]]["Propositions"]["x"], 1)
        self.assertTrue(all(model.model.states[edge.next_state]["Local States"] != [0, 0]
                            for edge in edges))

    def test_private_alias_and_default_shared_alias(self):
        spec = """
Agent A:
init q0
move[choice]: q0 -> q1
shared[2] sync: q1 -> q2
Agent B:
init q0
shared[2] sync[other]: q0 -> q1
FORMULA: <<A>>[](1==1)
"""
        model = self.parser.parseFromString(spec)
        model.generate()
        self.assertEqual(model.model.graph[0][0].actions, ["choice", "*"])
        edge = model.model.graph[model.model.graph[0][0].next_state][0]
        self.assertEqual(edge.actions, ["sync", "other"])

    def test_formula_negation_and_precedence(self):
        model = self.parser.parseFromString(MODEL.replace(
            "x==1\n", "!(x>1) && (x==0 || x==1)\n"))
        model.generate()
        winning_values = {model.model.states[index]["Propositions"]["x"]
                          for index in model.get_formula_winning_states()}
        self.assertEqual(winning_values, {0, 1})

    def test_whitespace_and_comments_are_not_statement_boundaries(self):
        spec = MODEL.replace("INITIAL: [x:=0]", "INITIAL: [\n # initial value\n x := 0\n]")
        spec = spec.replace("q0 [x+1==1] -> q1 [x:=1]",
                            "q0 [x +\n 1 == 1]\n -> q1 [x :=\n 1]")
        model = self.parser.parseFromString(spec)
        model.generate()
        self.assertEqual(model.states_count, 3)

    def test_shared_action_can_be_reused_in_different_states(self):
        spec = """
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
        model = self.parser.parseFromString(spec)
        model.generate()
        self.assertEqual(model.states_count, 3)
        self.assertEqual([edges[0].actions for edges in model.model.graph if edges],
                         [["choose", "accept"], ["choose", "accept"]])

    def test_rejects_unrepresentable_models(self):
        for spec in (
            MODEL.replace("shared[2] second[right]", "shared[3] second[right]"),
            MODEL.replace("x:=1", "x:=x+1"),
            MODEL.replace("x==1\n", "x<=1\n"),
            MODEL.replace("FORMULA: <<A>><>x==1", "FORMULA: <<Missing>><>x==1"),
            MODEL.replace("shared[2] first[left]: q0 -> q1",
                          "shared[2] first[left]: q0 -> q1\nshared[2] first[left]: q0 -> q2"),
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.parser.parseFromString(spec)


if __name__ == "__main__":
    unittest.main()
