"""Graphviz export of asynchronous local and global models."""

from collections import deque

from stv.parsers import TemporalOperator


_STYLE = (
    '\tedge[fontsize="10"]\n'
    '\tnode [\n'
    '\t\tshape=circle,\n'
    '\t\twidth=auto,\n'
    '\t\tcolor="black",\n'
    '\t\tfillcolor="#eeeeee",\n'
    '\t\tstyle="filled,solid",\n'
    '\t\tfontsize=8,\n'
    '\t\tfontname="Roboto"\n'
    '\t]\n'
    '\tfontname=Consolas\n'
    '\tlayout=dot\n'
)


def _quote(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _graph(name, kind, nodes, edges):
    return ('digraph %s{\n\tlabel=%s\n%s%s%s}\n' %
            (_quote(name), _quote("%s of %s" % (kind, name)), _STYLE,
             "".join("\t%s\n" % node for node in nodes),
             "".join("\t%s\n" % edge for edge in edges)))


def local_model_dot(local):
    nodes = []
    edges = []
    for state_id, transitions in enumerate(local.transitions):
        state_name = local.get_state_name(state_id)
        nodes.append('%s[label=%s, shape="record"]' %
                     (_quote(state_id), _quote("{{%s|%d}}" % (state_name, state_id))))
        for transition in transitions:
            target = local.get_state_id(transition.state_to)
            color = ', color="blue"' if transition.shared else ""
            edges.append('%s->%s[label=%s%s]' %
                         (_quote(state_id), _quote(target), _quote(transition.display_name), color))
    return _graph(local.agent_name, "LocalModel", nodes, edges)


def _has_cycle(graph, vertices, required):
    seen = set()
    order = []
    for root in vertices:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(graph[root]))]
        while stack:
            state, successors = stack[-1]
            successor = next(successors, None)
            if successor is None:
                order.append(state)
                stack.pop()
            elif successor in vertices and successor not in seen:
                seen.add(successor)
                stack.append((successor, iter(graph[successor])))
    reverse = {state: [] for state in vertices}
    for state in vertices:
        for successor in graph[state]:
            if successor in vertices:
                reverse[successor].append(state)
    seen.clear()
    for root in reversed(order):
        if root in seen:
            continue
        component = set()
        stack = [root]
        seen.add(root)
        while stack:
            state = stack.pop()
            component.add(state)
            for predecessor in reverse[state]:
                if predecessor not in seen:
                    seen.add(predecessor)
                    stack.append(predecessor)
        cyclic = len(component) > 1 or root in graph[root]
        if cyclic and component.intersection(required):
            return True
    return False


def strategy_outcome(model, strategy, agent_id, goal_states, temporal_operator):
    """Return reachable strategy edges, rejecting an invalid candidate."""
    graph = model.model.graph
    classes = model.model.epistemic_class_membership[agent_id]
    choices = {}
    for state, actions in enumerate(strategy):
        if actions is None:
            continue
        class_id = classes[state]
        key = ("class", class_id) if class_id != -1 else ("state", state)
        action = actions[0]
        if key in choices and choices[key] != action:
            raise ValueError("strategy assigns different actions to indistinguishable states")
        choices[key] = action

    visited = {0}
    pending = deque([0])
    outcome = set()
    while pending:
        state = pending.popleft()
        if temporal_operator == TemporalOperator.F and state in goal_states:
            continue
        class_id = classes[state]
        key = ("class", class_id) if class_id != -1 else ("state", state)
        action = choices.get(key)
        matched = False
        for index, edge in enumerate(graph[state]):
            if action is not None and edge.actions[agent_id] != action:
                continue
            matched = True
            outcome.add((state, index))
            if edge.next_state not in visited:
                visited.add(edge.next_state)
                pending.append(edge.next_state)
        if action is not None and graph[state] and not matched:
            raise ValueError("strategy selects an unavailable action in state %d" % state)
    successors = {state: [] for state in visited}
    for state, index in outcome:
        successors[state].append(graph[state][index].next_state)
    for state in visited:
        if not successors[state]:
            successors[state].append(state)
    non_goal = visited - set(goal_states)
    if temporal_operator == TemporalOperator.G and non_goal:
        raise ValueError("strategy reaches a state that violates the safety formula")
    if temporal_operator in (TemporalOperator.F, TemporalOperator.GF):
        if _has_cycle(successors, non_goal, non_goal):
            raise ValueError("strategy can remain outside the goal indefinitely")
    elif temporal_operator == TemporalOperator.FG:
        if _has_cycle(successors, visited, non_goal):
            raise ValueError("strategy can leave the goal infinitely often")
    return outcome


def global_model_dot(model, highlighted=None):
    highlighted = highlighted or set()
    local_models = model.local_models
    name = "||".join(local.agent_name for local in local_models)
    nodes = []
    edges = []
    for state_id, state in enumerate(model.model.states):
        local_states = state["Local States"]
        props = state["Propositions"]
        names = ",".join(local.get_state_name(local_states[i]) for i, local in enumerate(local_models))
        groups = []
        displayed = set()
        for i, local in enumerate(local_models):
            entries = ["/* lid = %d*/" % local_states[i]]
            for prop in sorted(props):
                if prop in local.local:
                    entries.append("%s=%s" % (prop, props[prop]))
                    displayed.add(prop)
            groups.append("{%s}" % "\n".join(entries))
        remaining = ["%s=%s" % (prop, props[prop]) for prop in sorted(props) if prop not in displayed]
        if remaining:
            groups.append("{%s}" % "\n".join(remaining))
        label = "{{%s|%d}|%s}" % (names, state_id, "|".join(groups))
        nodes.append('%s[label=%s, shape="record"]' % (_quote(state_id), _quote(label)))

        for index, edge in enumerate(model.model.graph[state_id]):
            origins = model.transition_origins[state_id][index]
            label = ",".join(transition.display_name for transition in origins)
            if (state_id, index) in highlighted:
                color = ', color="red"'
            elif any(transition.shared for transition in origins):
                color = ', color="blue"'
            else:
                color = ""
            edges.append('%s->%s[label=%s%s]' %
                         (_quote(state_id), _quote(edge.next_state), _quote(label), color))
    return _graph(name, "GlobalModel", nodes, edges)


def synchronous_model_dot(model, name, highlighted=None):
    highlighted = highlighted or set()
    nodes = []
    edges = []
    for state_id, state in enumerate(model.states):
        label = "%d\n%s" % (state_id, "\n".join("%s: %s" % item for item in state.items()))
        nodes.append('%s[label=%s, shape="box"]' % (_quote(state_id), _quote(label)))
        for index, edge in enumerate(model.model.graph[state_id]):
            color = ', color="red"' if (state_id, index) in highlighted else ""
            edges.append('%s->%s[label=%s%s]' %
                         (_quote(state_id), _quote(edge.next_state), _quote(edge.actions), color))
    return _graph(name, "GlobalModel", nodes, edges)
