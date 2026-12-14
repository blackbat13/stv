"""A-bisimulation check between two asynchronous models using a readable state mapping.

Mapping file format (one rule per line, ``#`` starts a comment)::

    <state pattern of the first model> -> <state pattern of the second model>

A state pattern is ``*`` (every state) or a comma-separated list of ``name=value`` terms that
a state must satisfy: ``name`` is either an agent name, in which case ``value`` is that agent's
local state, or a variable, in which case ``value`` is its integer value. A rule relates every
state of the first model matching the left pattern to every state of the second model matching
the right pattern, but only pairs with identical variable valuations (states that disagree on a
variable can never be bisimilar). Several rules for one state are combined, and every state of the
first model must be mapped to at least one state. Example::

    Controller=green -> Controller=open
    Controller=red -> Controller=closed
"""

import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

_TERM = re.compile(r"\s*([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(-?\s*\w+)\s*")


def _matcher(model, pattern: str):
    pattern = pattern.strip()
    if pattern == "*":
        return lambda state: True
    agents = {local.agent_name: index for index, local in enumerate(model.local_models)}
    variables = {name for state in model.states for name in state.props}
    terms = []
    for term in pattern.split(","):
        match = _TERM.fullmatch(term)
        if not match:
            raise ValueError("invalid state pattern %r (expected name=value terms or *)" % pattern)
        name, value = match.group(1), match.group(2).replace(" ", "")
        if name in agents:
            terms.append(("agent", agents[name], value))
        elif name in variables:
            if not re.fullmatch(r"-?\d+", value):
                raise ValueError("variable %s needs an integer value, got %r" % (name, value))
            terms.append(("variable", name, int(value)))
        else:
            raise ValueError("unknown agent or variable %r" % name)

    def matches(state):
        for kind, key, value in terms:
            if kind == "agent":
                if model.local_models[key].get_state_name(state.local_states[key]) != value:
                    return False
            elif state.props.get(key) != value:
                return False
        return True

    return matches


def _describe(model, state) -> str:
    terms = ["%s=%s" % (local.agent_name, local.get_state_name(state.local_states[index]))
             for index, local in enumerate(model.local_models)]
    return ", ".join(terms + ["%s=%s" % item for item in sorted(state.props.items())])


def parse_state_mapping(text: str, first, second) -> Dict[int, List[int]]:
    """Translate mapping rules into the state-id mapping used by SimpleModel.check_bisimulation."""
    mapping = defaultdict(set)
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            if line.count("->") != 1:
                raise ValueError("expected '<first model states> -> <second model states>'")
            left, right = line.split("->")
            left_matcher, right_matcher = _matcher(first, left), _matcher(second, right)
            left_ids = [state.id for state in first.states if left_matcher(state)]
            right_ids = [state.id for state in second.states if right_matcher(state)]
            if not left_ids:
                raise ValueError("left pattern matches no state of the first model")
            if not right_ids:
                raise ValueError("right pattern matches no state of the second model")
        except ValueError as exc:
            raise ValueError("mapping line %d: %s" % (number, exc)) from exc
        for state_id in left_ids:
            mapping[state_id].update(
                other for other in right_ids if first.states[state_id].props == second.states[other].props)
    unmapped = [state.id for state in first.states if not mapping.get(state.id)]
    if unmapped:
        raise ValueError("%d state(s) of the first model are not mapped to a state with the same variables, "
                         "e.g. {%s}" % (len(unmapped), _describe(first, first.states[unmapped[0]])))
    return {state_id: sorted(ids) for state_id, ids in mapping.items()}


def check_bisimulation(first, second, mapping_text: str):
    """Check A-bisimulation of two generated models, where A is the formula coalition's first agent.

    SimpleModel.check_bisimulation tests one direction, so the mapping is checked from the first
    model to the second and, inverted, from the second to the first. The models are bisimilar when
    both hold; every state of the second model must also be mapped from some state of the first.
    :return: (forward, backward) results.
    """
    agent = first.coalition[0]
    if second.coalition[0] != agent:
        raise ValueError("both formulas must start with the same coalition agent, got %s and %s"
                         % (agent, second.coalition[0]))
    if first.get_agent() != second.get_agent():
        raise ValueError("agent %s must have the same position in both models" % agent)
    mapping = parse_state_mapping(mapping_text, first, second)
    agent_id = first.get_agent()
    forward = first.model.check_bisimulation(second.model, mapping, [agent_id])

    inverse = defaultdict(list)
    for state_id, others in mapping.items():
        for other in others:
            inverse[other].append(state_id)
    backward = all(state.id in inverse for state in second.states)
    if backward:
        backward = second.model.check_bisimulation(first.model, dict(inverse), [agent_id])
    return forward, backward


def check_bisimulation_files(first_file, second_file, mapping_file):
    from stv.models.asynchronous.parser import NewGlobalModelParser
    models = []
    for name in (first_file, second_file):
        model = NewGlobalModelParser().parse(name)
        model.generate()
        models.append(model)
    return check_bisimulation(models[0], models[1], Path(mapping_file).read_text(encoding="utf-8"))
