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

    def test_self_relative_transition_updates_and_variable_copies(self):
        spec = """
Agent A:
LOCAL: [x, y]
PERSISTENT: [x, y]
INITIAL: [x:=0, y:=9]
init q0
copy: q0 -> q1 [x:=y]
increment: q1 -> q2 [x:=x+50]
FORMULA: <<A>><>x==59
"""
        model = self.parser.parseFromString(spec)
        model.generate()
        self.assertIn({"x": 59, "y": 9}, [dict(state.props) for state in model._states])
        transitions = model.local_models[0].transitions
        self.assertEqual(transitions[0][0].props, {"x": ("", "?y")})
        self.assertEqual(transitions[1][0].props, {"x": ("+", 50)})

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

    def test_semantics_keywords_select_existing_generation_modes(self):
        asynchronous = self.parser.parseFromString(
            MODEL.replace("FORMULA:", "SEMANTICS: asynchronous-actions\nFORMULA:"))
        with_interfaces = MODEL.replace("LOCAL: [x]\n", "LOCAL: [x]\nINTERFACE: []\n")
        with_interfaces = with_interfaces.replace("Agent B:\ninit", "Agent B:\nINTERFACE: [x]\ninit")
        variable_synchronized = self.parser.parseFromString(
            with_interfaces.replace("FORMULA:", "SEMANTICS: asynchronous-variables\nFORMULA:"))
        self.assertEqual(asynchronous.semantics, "asynchronous")
        self.assertEqual(variable_synchronized.semantics, "synchronous")
        self.assertEqual(variable_synchronized.local_models[0].interface, [])
        self.assertEqual(variable_synchronized.local_models[1].interface, ["x"])
        for legacy_keyword in ("asynchronous", "synchronous"):
            with self.subTest(keyword=legacy_keyword), self.assertRaises(ValueError):
                self.parser.parseFromString(
                    MODEL.replace("FORMULA:", "SEMANTICS: %s\nFORMULA:" % legacy_keyword))

    def test_interface_declarations_are_required_and_validated(self):
        asynchronous_variables = "SEMANTICS: asynchronous-variables\n" + MODEL
        with self.assertRaisesRegex(ValueError, "must declare INTERFACE"):
            self.parser.parseFromString(asynchronous_variables)

        with_interfaces = MODEL.replace("LOCAL: [x]\n", "LOCAL: [x]\nINTERFACE: []\n")
        with_interfaces = with_interfaces.replace("Agent B:\ninit", "Agent B:\nINTERFACE: [x]\ninit")
        valid = "SEMANTICS: asynchronous-variables\n" + with_interfaces
        action_semantics_with_interfaces = MODEL.replace(
            "LOCAL: [x]\n", "LOCAL: [x]\nINTERFACE: []\n")
        with self.assertRaisesRegex(ValueError, "only allowed with"):
            self.parser.parseFromString(action_semantics_with_interfaces)

        invalid_cases = (
            (with_interfaces.replace("INTERFACE: [x]", "INTERFACE: [missing]"),
             "must be LOCAL to another agent"),
            (with_interfaces.replace("Agent A:\nLOCAL: [x]\nINTERFACE: []",
                                     "Agent A:\nLOCAL: [x]\nINTERFACE: [x]"),
             "cannot also be LOCAL"),
            (with_interfaces.replace("shared[2] second[right]: q0 -> q2",
                                     "shared[2] second[right]: q0 -> q2 [x:=2]"),
             "cannot modify INTERFACE variable"),
            (with_interfaces.replace("INTERFACE: [x]", "INTERFACE: []").replace(
                "shared[2] second[right]: q0 -> q2",
                "shared[2] second[right]: q0 -> q2 [x:=2]"),
             "cannot modify LOCAL variable .* owned by another agent"),
        )
        for spec, error in invalid_cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.parser.parseFromString(valid.split("\n", 1)[0] + "\n" + spec)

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

    def test_formula_negative_integer_operands(self):
        spec = """
Agent A:
LOCAL: [x]
INITIAL: [x:=-1]
init q0
move: q0 -> q1 [x:=0]
FORMULA: <<A>>[](x!=-1)
"""
        for expression, expected in (
                ("x!=-1", {0}), ("x==-1", {-1}),
                ("x>-1", {0}), ("-1==x", {-1}),
                ("!(-1>x)", {-1, 0})):
            with self.subTest(expression=expression):
                model = self.parser.parseFromString(spec.replace("x!=-1", expression))
                model.generate()
                winning = {model.model.states[index]["Propositions"]["x"]
                           for index in model.get_formula_winning_states()}
                self.assertEqual(winning, expected)

    def test_shared_action_with_guarded_alternatives(self):
        spec = """
Agent A:
LOCAL: [x]
INITIAL: [x:=1]
init q0
shared[2] sync[choose]: q0 -> q1
Agent B:
init q0
shared[2] sync[accept]: q0 [x==0] -> q1
shared[2] sync[accept]: q0 [x==1] -> q2
FORMULA: <<A>><>x==1
"""
        for reduction in (False, True):
            for value, destination in ((0, "q1"), (1, "q2")):
                with self.subTest(reduction=reduction, value=value):
                    model = self.parser.parseFromString(spec.replace("x:=1", "x:=%d" % value))
                    model.generate(reduction=reduction)
                    edge = model.model.graph[0][0]
                    self.assertEqual(edge.actions, ["choose", "accept"])
                    self.assertEqual(model.model.states[edge.next_state]["Local States"],
                                     [1, 1 if value == 0 else 2])
                    self.assertEqual(model.transition_origins[0][0][1].state_to, destination)

    def test_overlapping_shared_alternatives_report_ambiguity(self):
        spec = """
Agent A:
LOCAL: [x]
INITIAL: [x:=1]
init q0
shared[2] sync: q0 -> q1
Agent B:
init q0
shared[2] sync: q0 [x==1] -> q1
shared[2] sync: q0 [x>0] -> q2
FORMULA: <<A>><>x==1
"""
        for reduction in (False, True):
            with self.subTest(reduction=reduction):
                model = self.parser.parseFromString(spec)
                with self.assertRaisesRegex(ValueError, "multiple enabled shared transitions.*sync"):
                    model.generate(reduction=reduction)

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
            MODEL.replace("x:=1", "x:=y+1"),
            MODEL.replace("x==1\n", "x<=1\n"),
            MODEL.replace("FORMULA: <<A>><>x==1", "FORMULA: <<Missing>><>x==1"),
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.parser.parseFromString(spec)


if __name__ == "__main__":
    unittest.main()
