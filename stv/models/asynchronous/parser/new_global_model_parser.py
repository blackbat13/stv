"""Parser for the named-local-action asynchronous model format."""

import ast
import keyword
import re
from pathlib import Path

from stv.models.asynchronous import GlobalModel, LocalModel, LocalTransition
from stv.models.asynchronous.global_model import LogicType


_IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
SEMANTICS = ("asynchronous-actions", "asynchronous-variables")
_SEMANTICS_MODES = {
    "asynchronous-actions": "asynchronous",
    "asynchronous-variables": "synchronous",
}
_NUMERIC = (ast.Constant, getattr(ast, "Num", ast.Constant))
_LITERALS = _NUMERIC + (getattr(ast, "NameConstant", ast.Constant),)
_AGENT = re.compile(r"Agent\s+(%s)\s*:" % _IDENT)
_TRANSITION = re.compile(
    r"(?:shared\s*\[\s*(\d+)\s*\]\s+)?(%s)(?:\s*\[\s*(%s)\s*\])?\s*:\s*"
    r"(%s)\s*(?:\[([^\[\]]+)\])?\s*->\s*(%s)"
    r"\s*(?:\[([^\[\]]*)\])?\s*" % (_IDENT, _IDENT, _IDENT, _IDENT)
)
_TOKEN = re.compile(
    r"(?P<space>\s+)|(?P<comment>\#[^\n]*)|(?P<name>%s)|(?P<number>\d+)|"
    r"(?P<operator>->|:=|\|\||&&|==|!=|>=|<=|[][():!,+\-*/%%<>])|(?P<invalid>.)"
    % _IDENT
)


def _statements(text):
    tokens = []
    line = 1
    for match in _TOKEN.finditer(text):
        value = match.group()
        if match.lastgroup == "invalid":
            raise ValueError("line %d: unexpected character %r" % (line, value))
        if match.lastgroup not in ("space", "comment"):
            tokens.append((value, line))
        line += value.count("\n")

    index = 0
    while index < len(tokens):
        start = index
        line_number = tokens[start][1]

        def take(expected=None):
            nonlocal index
            if index >= len(tokens) or (expected is not None and tokens[index][0] != expected):
                raise ValueError("line %d: expected %s" % (line_number, expected or "a token"))
            value = tokens[index][0]
            index += 1
            return value

        def bracket():
            take("[")
            depth = 1
            while depth:
                token = take()
                if token == "[":
                    depth += 1
                elif token == "]":
                    depth -= 1

        token = take()
        if token == "Agent":
            take()
            take(":")
        elif token in ("LOCAL", "INTERFACE", "PERSISTENT", "INITIAL"):
            take(":")
            bracket()
        elif token == "SEMANTICS":
            take(":")
            while index < len(tokens) and tokens[index][1] == line_number:
                take()
        elif token == "init":
            if index < len(tokens) and tokens[index][0] == ":":
                take(":")
            take()
        elif token == "FORMULA":
            take(":")
            while index < len(tokens) and tokens[index][0] not in ("Agent", "FORMULA"):
                take()
        else:
            if token == "shared":
                bracket()
                take()
            if index < len(tokens) and tokens[index][0] == "[":
                bracket()
            take(":")
            take()
            if index < len(tokens) and tokens[index][0] == "[":
                bracket()
            take("->")
            take()
            if index < len(tokens) and tokens[index][0] == "[":
                bracket()
        yield line_number, " ".join(value for value, _ in tokens[start:index])


def _names(text):
    match = re.fullmatch(r"\s*\[(.*)\]\s*", text)
    if not match:
        raise ValueError("expected a bracketed list")
    items = [item.strip() for item in match.group(1).split(",")]
    if items == [""]:
        return []
    if any(not re.fullmatch(_IDENT, item) for item in items):
        raise ValueError("expected a list of identifiers")
    if len(set(items)) != len(items):
        raise ValueError("duplicate identifier in list")
    return items


def _validate_interfaces(agents, asynchronous_variables, updates_by_agent):
    for agent in agents:
        if agent["interface"] is not None and not asynchronous_variables:
            raise ValueError("INTERFACE is only allowed with SEMANTICS: asynchronous-variables "
                             "(agent %s)" % agent["name"])
        if asynchronous_variables and agent["interface"] is None:
            raise ValueError("agent %s must declare INTERFACE under "
                             "SEMANTICS: asynchronous-variables" % agent["name"])

    if not asynchronous_variables:
        return

    local_owners = {}
    for agent in agents:
        for variable in agent["local"] or []:
            local_owners.setdefault(variable, set()).add(agent["name"])

    for agent, updates in zip(agents, updates_by_agent):
        local = set(agent["local"] or [])
        interface = set(agent["interface"])
        for variable in agent["interface"]:
            if variable in local:
                raise ValueError("INTERFACE variable %r for agent %s cannot also be LOCAL "
                                 "to that agent" % (variable, agent["name"]))
            if not (local_owners.get(variable, set()) - {agent["name"]}):
                raise ValueError("INTERFACE variable %r for agent %s must be LOCAL to another "
                                 "agent" % (variable, agent["name"]))
        for variable in updates:
            if variable in interface:
                raise ValueError("agent %s cannot modify INTERFACE variable %r"
                                 % (agent["name"], variable))
            if local_owners.get(variable, set()) - {agent["name"]} and variable not in local:
                raise ValueError("agent %s cannot modify LOCAL variable %r owned by another agent"
                                 % (agent["name"], variable))


def _assignments(text):
    result = {}
    if not text.strip():
        return result
    for item in text.split(","):
        match = re.fullmatch(r"\s*(%s)\s*(?::=|=)\s*(-?\s*\d+)\s*" % _IDENT, item)
        if not match:
            raise ValueError("expected an integer assignment")
        name, value = match.groups()
        if name in result:
            raise ValueError("duplicate assignment to %s" % name)
        result[name] = int(value.replace(" ", ""))
    return result


def _transition_updates(text):
    result = {}
    if not text.strip():
        return result
    for item in text.split(","):
        match = re.fullmatch(
            r"\s*(%s)\s*(?::=|=)\s*(?:(%s)\s*([+-])\s*(\d+)|(%s)|(-?\s*\d+))\s*"
            % (_IDENT, _IDENT, _IDENT), item)
        if not match:
            raise ValueError("expected an integer assignment, variable copy, or "
                             "self-relative integer update")
        name, source, operator, amount, reference, value = match.groups()
        if name in result:
            raise ValueError("duplicate assignment to %s" % name)
        if source is not None:
            if source != name:
                raise ValueError("relative updates must reference the assigned variable")
            result[name] = (operator, int(amount))
        elif reference is not None:
            result[name] = ("", "?" + reference)
        else:
            result[name] = ("", int(value.replace(" ", "")))
    return result


def _guard(text):
    if not text:
        return [], ""
    if any(keyword.iskeyword(name) for name in re.findall(_IDENT, text)):
        raise ValueError("Python keywords cannot be used as guard or formula variables")
    expression = re.sub(r"!(?!=)", " not ", text.replace("&&", " and ").replace("||", " or ")).strip()
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid guard") from exc
    allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub,
               ast.BinOp, ast.Add, ast.Sub, ast.Mult,
               ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
               ast.Name, ast.Load) + _LITERALS
    if any(not isinstance(node, allowed) for node in ast.walk(tree)):
        raise ValueError("unsupported guard expression")
    if any(isinstance(node, ast.Compare) and len(node.ops) != 1 for node in ast.walk(tree)):
        raise ValueError("chained comparisons are not supported")
    if any(isinstance(node, _LITERALS)
           and type(node.value if hasattr(node, "value") else node.n) not in (int, bool)
           for node in ast.walk(tree)):
        raise ValueError("unsupported guard value")
    conditions = []
    operators = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
                 ast.Gt: ">", ast.GtE: ">="}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Compare) and len(node.ops) == 1
                and isinstance(node.left, ast.Name)
                and isinstance(node.comparators[0], (ast.Name,) + _LITERALS)):
            right = node.comparators[0]
            value = right.id if isinstance(right, ast.Name) else (
                right.value if hasattr(right, "value") else right.n)
            conditions.append((node.left.id, str(value),
                               operators[type(node.ops[0])]))
    return conditions, expression


def _formula(text):
    match = re.fullmatch(r"\s*<\s*<\s*(.*?)\s*>\s*>\s*(<\s*>|\[\s*\]|F|G|FG|GF)\s*(.+?)\s*", text)
    if not match:
        raise ValueError("expected an ATL formula with a nonempty coalition and expression")
    agents, temporal, expression = match.groups()
    agents = [agent.strip() for agent in agents.split(",")]
    if not agents or any(not re.fullmatch(_IDENT, agent) for agent in agents):
        raise ValueError("expected a nonempty coalition of agent names")
    _, python_expression = _guard(expression)
    try:
        tree = ast.parse(python_expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid formula expression") from exc
    def render_expression(node, negated=False):
        if isinstance(node, ast.BoolOp):
            conjunction = isinstance(node.op, ast.And) != negated
            operator = "&" if conjunction else "|"
            return "(" + operator.join(render_expression(value, negated) for value in node.values) + ")"
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return render_expression(node.operand, not negated)
        elif isinstance(node, ast.Compare):
            if len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Eq, ast.NotEq, ast.Gt)):
                raise ValueError("formula comparison is not supported by GlobalModel")
            operands = []
            for part in (node.left, node.comparators[0]):
                if not (isinstance(part, ast.Name) or
                        isinstance(part, _NUMERIC) and
                        type(part.value if hasattr(part, "value") else part.n) is int):
                    raise ValueError("formula operands must be names or nonnegative integers")
                operands.append(part.id if isinstance(part, ast.Name) else
                                str(part.value if hasattr(part, "value") else part.n))
            left, right = operands
            if isinstance(node.ops[0], ast.Gt) and negated:
                return "((%s>%s)|(%s=%s))" % (right, left, left, right)
            operator = ">" if isinstance(node.ops[0], ast.Gt) else (
                "!=" if isinstance(node.ops[0], ast.Eq) == negated else "=")
            return "(%s%s%s)" % (left, operator, right)
        else:
            raise ValueError("formula must consist of comparisons")

    expression = "(" + render_expression(tree.body) + ")"
    temporal = re.sub(r"\s+", "", temporal)
    temporal = {"<>": "F", "[]": "G"}.get(temporal, temporal)
    return "<<%s>>%s%s" % (",".join(agents), temporal, expression), agents


class NewGlobalModelParser:
    """Parse named-local-action models into the existing GlobalModel."""

    def parse(self, file_name):
        return self.parseFromString(Path(file_name).read_text(encoding="utf-8"))

    def parseFromString(self, file_string):
        return self.parseLines(file_string.splitlines())

    def parseLines(self, lines):
        agents = []
        current = None
        formula = None
        semantics = None
        for line_number, line in _statements("".join(
                line if line.endswith("\n") else line + "\n" for line in lines)):
            try:
                header = _AGENT.fullmatch(line)
                if header:
                    name = header.group(1)
                    if any(agent["name"] == name for agent in agents):
                        raise ValueError("duplicate agent %s" % name)
                    current = {"name": name, "local": [], "interface": None,
                               "persistent": [], "initial": {},
                               "init": None, "transitions": [], "declarations": set()}
                    agents.append(current)
                elif re.match(r"^SEMANTICS\s*:", line):
                    if semantics is not None:
                        raise ValueError("duplicate SEMANTICS")
                    semantics = re.sub(r"\s+", "", line.split(":", 1)[1])
                    if semantics not in SEMANTICS:
                        raise ValueError("SEMANTICS must be one of: %s" % ", ".join(SEMANTICS))
                elif re.match(r"^FORMULA\s*:", line):
                    if formula is not None:
                        raise ValueError("duplicate FORMULA")
                    formula = _formula(line.split(":", 1)[1])
                    current = None
                elif current is None:
                    raise ValueError("expected an agent or FORMULA")
                elif re.match(r"^(LOCAL|INTERFACE|PERSISTENT|INITIAL)\s*:", line):
                    key, value = line.split(":", 1)
                    key = key.strip()
                    if key in current["declarations"]:
                        raise ValueError("duplicate %s" % key)
                    current["declarations"].add(key)
                    if key == "INITIAL":
                        match = re.fullmatch(r"\s*\[(.*)\]\s*", value)
                        if not match:
                            raise ValueError("expected a bracketed INITIAL list")
                        current["initial"] = _assignments(match.group(1))
                    else:
                        current[key.lower()] = _names(value)
                elif re.match(r"^init\b", line):
                    match = re.fullmatch(r"init\s*:?\s+(%s)" % _IDENT, line)
                    if not match or current["init"] is not None:
                        raise ValueError("invalid or duplicate init")
                    current["init"] = match.group(1)
                else:
                    match = _TRANSITION.fullmatch(line)
                    if not match:
                        raise ValueError("invalid transition")
                    count, action, local, source, guard, target, updates = match.groups()
                    if count is not None and int(count) < 1:
                        raise ValueError("shared participant count must be positive")
                    conditions, condition_string = _guard(guard)
                    props = _transition_updates(updates or "")
                    transition = LocalTransition(source, target, action, count is not None,
                                                 conditions, props, condition_string)
                    transition.prot_name = local if local is not None else action
                    current["transitions"].append((transition, int(count) if count else None))
            except ValueError as exc:
                raise ValueError("line %d: %s" % (line_number, exc)) from exc

        if not agents or formula is None:
            raise ValueError("model requires agents and a FORMULA")
        formula_text, coalition = formula
        if any(name not in {agent["name"] for agent in agents} for name in coalition):
            raise ValueError("formula references an unknown agent")

        updates_by_agent = [
            {name for transition, _ in agent["transitions"] for name in transition.props}
            for agent in agents
        ]
        _validate_interfaces(agents, semantics == "asynchronous-variables", updates_by_agent)

        shared = {}
        initial = {}
        all_persistent = not any("PERSISTENT" in agent["declarations"] for agent in agents)
        variables = []
        persistent = []
        local_models = []
        for agent_id, agent in enumerate(agents):
            if agent["init"] is None:
                raise ValueError("agent %s has no init state" % agent["name"])
            for name, value in agent["initial"].items():
                if name in initial:
                    raise ValueError("duplicate initial value for %s" % name)
                initial[name] = value
            if all_persistent:
                variables.extend(agent["local"] + list(agent["initial"]))
                variables.extend(name for transition, _ in agent["transitions"] for name in transition.props)
            persistent.extend(name for name in agent["persistent"] if name not in persistent)
            states = {agent["init"]: 0}
            transitions = [[]]
            actions = set()
            seen = set()
            aliases = {}
            for transition_id, (transition, count) in enumerate(agent["transitions"]):
                transition.id = transition_id
                transition.agent_id = agent_id
                if transition.shared:
                    key = (transition.action, transition.state_from)
                    if key in seen:
                        raise ValueError("agent %s has multiple shared transitions for %s in %s"
                                         % (agent["name"], *key))
                    seen.add(key)
                    if transition.action in aliases and aliases[transition.action] != transition.prot_name:
                        raise ValueError("shared action %s has inconsistent local names for %s"
                                         % (transition.action, agent["name"]))
                    aliases[transition.action] = transition.prot_name
                    shared.setdefault(transition.action, {}).setdefault(agent_id, set()).add(count)
                else:
                    transition.action = "__private__:%d:%s" % (agent_id, transition.action)
                actions.add(transition.action)
                for state in (transition.state_from, transition.state_to):
                    if state not in states:
                        states[state] = len(states)
                        transitions.append([])
                transitions[states[transition.state_from]].append(transition)
            local_models.append(LocalModel(agent_id, agent["name"], states, transitions, [], actions,
                                           agent["interface"] or [], agent["local"]))
        for action, participants in shared.items():
            counts = {count for values in participants.values() for count in values}
            if counts != {len(participants)}:
                raise ValueError("shared action %s has inconsistent participant count" % action)
        if all_persistent:
            persistent = list(dict.fromkeys(variables))
        return GlobalModel(local_models, [], [], persistent, [], [], LogicType.ATL, formula_text,
                           True, _SEMANTICS_MODES[semantics or "asynchronous-actions"], initial)
