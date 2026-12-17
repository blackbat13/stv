"""Assumption-guarantee decomposition of named-local-action asynchronous models.

The specification is a model in the new format whose agents are divided into groups::

    Group 1:
    Agent A: ...
    FORMULA: <<A>><>x==1

    Group 2:
    Agent B: ...

An optional ``SEMANTICS: asynchronous-actions|asynchronous-variables`` line is accepted.
Every generated specification, including the global model, uses
``SEMANTICS: asynchronous-variables``
(synchronization over variables rather than only actions). In it the agents of
the other groups are abstracted: variables outside the group's view are removed from their
guards (treated as true), updates, and declarations.
Every agent must provide an ``INTERFACE`` list, which may be empty.
"""

import ast
import re
from pathlib import Path

from stv.models.asynchronous.parser.new_global_model_parser import (
    NewGlobalModelParser, SEMANTICS, _AGENT, _IDENT, _TRANSITION, _assignments, _formula,
    _guard, _names, _statements, _validate_interfaces)

_GROUP = re.compile(r"\s*Group\s+(\w+)\s*:\s*(?:#.*)?")
_COMPARISONS = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
_NEGATED = {ast.Eq: "!=", ast.NotEq: "==", ast.Lt: ">=", ast.LtE: ">", ast.Gt: "<=", ast.GtE: "<"}


def _names_in(node):
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _operand(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.UnaryOp):
        return "-" + _operand(node.operand)
    if isinstance(node, ast.BinOp):
        operator = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*"}[type(node.op)]
        return "(%s %s %s)" % (_operand(node.left), operator, _operand(node.right))
    raise ValueError("unsupported guard expression")


def _restrict(node, visible, negated=False):
    """Render a guard keeping only comparisons over visible variables.

    A comparison over any other variable is replaced by true (None), which can only
    enable more behaviour; negations are pushed down so that this stays an over-approximation.
    """
    if isinstance(node, ast.BoolOp):
        parts = [_restrict(value, visible, negated) for value in node.values]
        parts = [part if part is None or not re.search(r"&&|\|\|", part) else "(%s)" % part
                 for part in parts]
        conjunction = isinstance(node.op, ast.And) != negated
        if conjunction:
            parts = [part for part in parts if part is not None]
            return " && ".join(parts) if parts else None
        if any(part is None for part in parts):
            return None
        return " || ".join(parts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _restrict(node.operand, visible, not negated)
    if isinstance(node, ast.Compare):
        if not _names_in(node) <= visible:
            return None
        operators = _NEGATED if negated else _COMPARISONS
        return "%s %s %s" % (_operand(node.left), operators[type(node.ops[0])], _operand(node.comparators[0]))
    raise ValueError("unsupported guard expression")


def _render_guard(text, visible):
    """Return the guard rewritten for the given visible variables, or "" if nothing remains."""
    if not text:
        return ""
    _, expression = _guard(text)
    return _restrict(ast.parse(expression, mode="eval").body, visible) or ""


class AssumptionSpecification:
    """Parsed assumption specification with its agent groups."""

    def __init__(self, agents, groups):
        self.agents = agents
        self.groups = groups

    def group_models(self, group):
        """Specification text for one group, with the other agents abstracted."""
        visible = set(group["visible"])
        return self._render(visible, set(group["agents"]), group["formula"], "asynchronous-variables")

    def global_model(self):
        """Specification text containing all agents and the first group formula."""
        formula = next((group["formula"] for group in self.groups if group["formula"]), None)
        return self._render(None, set(), formula, "asynchronous-variables")

    def _render(self, visible, kept, formula, semantics):
        lines = ["SEMANTICS: " + semantics, ""]
        for agent in self.agents:
            lines.extend(self._render_agent(agent, None if agent["name"] in kept else visible))
            lines.append("")
        lines.append("FORMULA: " + formula)
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_agent(agent, visible):
        def keep(names):
            return [name for name in names if visible is None or name in visible]

        lines = ["Agent %s:" % agent["name"]]
        if agent["local"] is not None:
            lines.append("LOCAL: [%s]" % ", ".join(keep(agent["local"])))
        if agent["interface"] is not None:
            lines.append("INTERFACE: [%s]" % ", ".join(keep(agent["interface"])))
        if agent["persistent"] is not None:
            lines.append("PERSISTENT: [%s]" % ", ".join(keep(agent["persistent"])))
        if agent["initial"] is not None:
            lines.append("INITIAL: [%s]" % ", ".join(
                "%s:=%d" % (name, value) for name, value in agent["initial"].items()
                if visible is None or name in visible))
        lines.append("init " + agent["init"])
        for transition in agent["transitions"]:
            text = ""
            if transition["count"] is not None:
                text += "shared[%s] " % transition["count"]
            text += transition["action"]
            if transition["local"] is not None:
                text += "[%s]" % transition["local"]
            guard = (re.sub(r"\(\s+|\s+\)", lambda m: m.group().strip(), transition["guard"])
                     if visible is None else _render_guard(transition["guard"], visible))
            text += ": %s%s -> %s" % (transition["source"], " [%s]" % guard.strip() if guard else "",
                                      transition["target"])
            updates = ["%s:=%d" % (name, value) for name, value in transition["updates"].items()
                       if visible is None or name in visible]
            if updates:
                text += " [%s]" % ", ".join(updates)
            lines.append(text)
        return lines


class AssumptionParser:
    """Parse an assumption specification and generate per-group model specifications."""

    def parseFile(self, file_name) -> AssumptionSpecification:
        return self.parseString(Path(file_name).read_text(encoding="utf-8"))

    def parseString(self, text) -> AssumptionSpecification:
        lines = text.splitlines()
        headers = []
        for number, line in enumerate(lines, 1):
            match = _GROUP.fullmatch(line)
            if match:
                headers.append((number, match.group(1)))
                lines[number - 1] = ""
        if not headers:
            raise ValueError("assumption specification requires at least one Group")
        names = [name for _, name in headers]
        if len(set(names)) != len(names):
            raise ValueError("duplicate group name")

        statements = list(_statements("\n".join(lines) + "\n"))
        agents, groups = [], {name: {"name": name, "agents": [], "formula": None, "coalition": []}
                              for name in names}
        current = None
        semantics = None
        for index, (number, statement) in enumerate(statements):
            if statement.startswith("SEMANTICS"):
                value = re.sub(r"\s+", "", statement.split(":", 1)[1])
                if semantics is not None or value not in SEMANTICS:
                    raise ValueError("line %d: duplicate or invalid SEMANTICS" % number)
                semantics = value
                continue
            owners = [name for line, name in headers if line <= number]
            if not owners:
                raise ValueError("line %d: expected a Group header" % number)
            group = groups[owners[-1]]
            try:
                if statement.startswith("FORMULA"):
                    if group["formula"] is not None:
                        raise ValueError("duplicate FORMULA in group %s" % group["name"])
                    end = statements[index + 1][0] if index + 1 < len(statements) else len(lines) + 1
                    raw = " ".join(re.sub(r"#.*", "", line) for line in lines[number - 1:end - 1])
                    raw = raw.split(":", 1)[1].strip()
                    group["formula"] = " ".join(raw.split())
                    group["coalition"] = _formula(raw)[1]
                    group["formula_names"] = set(re.findall(
                        _IDENT, re.sub(r"^(FG|GF|F|G)", "", _formula(raw)[0].split(">>", 1)[1])))
                    current = None
                elif _AGENT.fullmatch(statement):
                    name = _AGENT.fullmatch(statement).group(1)
                    if any(agent["name"] == name for agent in agents):
                        raise ValueError("duplicate agent %s" % name)
                    current = {"name": name, "group": group["name"], "local": None, "interface": None,
                               "persistent": None, "initial": None, "init": None, "transitions": []}
                    agents.append(current)
                    group["agents"].append(name)
                elif current is None:
                    raise ValueError("expected an agent")
                elif re.match(r"(LOCAL|INTERFACE|PERSISTENT|INITIAL)\s*:", statement):
                    key, value = statement.split(":", 1)
                    key = key.strip()
                    if key == "INTERFACE" and current["interface"] is not None:
                        raise ValueError("duplicate INTERFACE")
                    if key == "INITIAL":
                        current["initial"] = _assignments(value.strip()[1:-1])
                    else:
                        current[key.lower()] = _names(value)
                elif re.match(r"init\b", statement):
                    current["init"] = statement.replace(":", " ").split()[1]
                else:
                    match = _TRANSITION.fullmatch(statement)
                    if not match:
                        raise ValueError("invalid transition")
                    count, action, local, source, guard, target, updates = match.groups()
                    current["transitions"].append({
                        "count": count, "action": action, "local": local, "source": source,
                        "guard": guard or "", "target": target, "updates": _assignments(updates or "")})
            except ValueError as exc:
                raise ValueError("line %d: %s" % (number, exc)) from exc

        group_list = [groups[name] for name in names]
        updates_by_agent = [
            {name for transition in agent["transitions"] for name in transition["updates"]}
            for agent in agents
        ]
        _validate_interfaces(agents, True, updates_by_agent)

        for group in group_list:
            if group["formula"] is None:
                continue
            if not group["agents"] or not set(group["coalition"]) <= set(group["agents"]):
                raise ValueError("formula of group %s may only name agents from that group" % group["name"])
            visible = set(group["formula_names"])
            for agent in agents:
                if agent["group"] == group["name"]:
                    visible.update(agent["local"] or [])
                    visible.update(agent["interface"] or [])
                    for transition in agent["transitions"]:
                        visible.update(transition["updates"])
                        if transition["guard"]:
                            visible.update(re.findall(_IDENT, transition["guard"]))
            group["visible"] = visible
        spec = AssumptionSpecification(agents, group_list)
        if not any(group["formula"] for group in group_list):
            raise ValueError("assumption specification requires a FORMULA in at least one group")
        for _, text in self.generate(spec):
            NewGlobalModelParser().parseFromString(text)
        return spec

    @staticmethod
    def generate(spec):
        """Yield (name, specification text) for the global model and each group with a formula."""
        yield "global", spec.global_model()
        for group in spec.groups:
            if group["formula"]:
                yield "assumption-" + group["name"], spec.group_models(group)
