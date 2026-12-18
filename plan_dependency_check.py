#!/usr/bin/env python3
"""Validate the dependency graph of an inspectable agent plan.

Before a human approves a plan, its step graph should actually be
executable. This checker answers, from the plan JSON alone:

- Are step ids unique, and does every ``depends_on`` point at a real step?
- Is there a self-dependency or a cycle (reported as an explicit path)?
- If the plan carries a proposed execution ``order``, does every
  dependency appear before the step that needs it?
- Which steps can run in parallel (topological levels), and what is the
  critical path — the longest chain that bounds total run time?

Verdict is ``READY`` only when there are no issues; otherwise ``BLOCKED``
with every issue named. Pure standard library, no execution, no side
effects — it inspects the plan, it never runs it.

Plan shape::

    {"steps": [{"id": "fetch", "depends_on": []},
               {"id": "summarise", "depends_on": ["fetch"]}],
     "order": ["fetch", "summarise"]}          # order is optional

Usage:
    python3 plan_dependency_check.py examples/sample-plan.json [--json]
Exit code 0 when READY, 1 when BLOCKED, 2 on unreadable input.
"""
import json
import sys
from collections import defaultdict, deque


def _steps(plan):
    steps = plan.get("steps") if isinstance(plan, dict) else None
    if not isinstance(steps, list):
        raise ValueError("plan must be an object with a 'steps' list")
    return steps


def find_cycle(graph):
    """Return one cycle as a path [a, b, ..., a], or None if acyclic.

    ``graph`` maps step id -> list of dependency ids (edges step -> dep).
    Iterative DFS so deep plans do not hit the recursion limit.
    """
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {node: WHITE for node in graph}
    for start in graph:
        if colour[start] != WHITE:
            continue
        stack = [(start, iter(graph[start]))]
        path = [start]
        colour[start] = GREY
        while stack:
            node, deps = stack[-1]
            advanced = False
            for dep in deps:
                if dep not in graph:
                    continue
                if colour[dep] == GREY:
                    return path[path.index(dep):] + [dep]
                if colour[dep] == WHITE:
                    colour[dep] = GREY
                    stack.append((dep, iter(graph[dep])))
                    path.append(dep)
                    advanced = True
                    break
            if not advanced:
                colour[node] = BLACK
                stack.pop()
                path.pop()
    return None


def topological_levels(graph):
    """Group steps into parallel levels; level 0 has no dependencies.

    Assumes the graph is acyclic and every dependency exists.
    """
    remaining = {node: set(deps) for node, deps in graph.items()}
    levels = []
    done = set()
    while remaining:
        ready = sorted(n for n, deps in remaining.items() if deps <= done)
        if not ready:  # cycle — caller reports it; do not loop forever
            break
        levels.append(ready)
        done.update(ready)
        for node in ready:
            del remaining[node]
    return levels


def critical_path(graph, levels):
    """Longest dependency chain, as a list of step ids in run order."""
    depth, via = {}, {}
    for level in levels:
        for node in level:
            deps = [d for d in graph[node] if d in depth]
            if deps:
                best = max(deps, key=lambda d: depth[d])
                depth[node], via[node] = depth[best] + 1, best
            else:
                depth[node], via[node] = 1, None
    if not depth:
        return []
    end = max(depth, key=lambda n: depth[n])
    chain = []
    while end is not None:
        chain.append(end)
        end = via[end]
    return list(reversed(chain))


def check(plan):
    """Return the full report dict for a parsed plan."""
    steps = _steps(plan)
    issues = []

    ids = [s.get("id") for s in steps if isinstance(s, dict)]
    seen, duplicates = set(), set()
    for step_id in ids:
        if step_id in seen:
            duplicates.add(step_id)
        seen.add(step_id)
    for step_id in sorted(d for d in duplicates if d):
        issues.append({"kind": "duplicate_id", "step": step_id,
                       "detail": f"step id '{step_id}' appears more than once"})

    graph = {}
    for step in steps:
        if not isinstance(step, dict) or not step.get("id"):
            issues.append({"kind": "missing_id", "step": None,
                           "detail": "a step has no 'id'"})
            continue
        deps = step.get("depends_on") or []
        if not isinstance(deps, list):
            issues.append({"kind": "bad_depends_on", "step": step["id"],
                           "detail": "'depends_on' must be a list of step ids"})
            deps = []
        graph[step["id"]] = list(dict.fromkeys(deps))  # dedupe, keep order

    for step_id, deps in graph.items():
        for dep in deps:
            if dep == step_id:
                issues.append({"kind": "self_dependency", "step": step_id,
                               "detail": f"'{step_id}' depends on itself"})
            elif dep not in graph:
                issues.append({"kind": "missing_dependency", "step": step_id,
                               "detail": f"'{step_id}' depends on unknown step '{dep}'"})

    cycle = find_cycle({n: [d for d in deps if d != n]
                        for n, deps in graph.items()})
    if cycle:
        issues.append({"kind": "cycle", "step": cycle[0],
                       "detail": "dependency cycle: " + " -> ".join(cycle)})

    order = plan.get("order")
    if order is not None:
        if not isinstance(order, list):
            issues.append({"kind": "bad_order", "step": None,
                           "detail": "'order' must be a list of step ids"})
        else:
            position = {}
            for i, step_id in enumerate(order):
                if step_id not in graph:
                    issues.append({"kind": "unknown_in_order", "step": step_id,
                                   "detail": f"'{step_id}' in order is not a step"})
                elif step_id in position:
                    issues.append({"kind": "duplicate_in_order", "step": step_id,
                                   "detail": f"'{step_id}' appears twice in order"})
                else:
                    position[step_id] = i
            for step_id in graph:
                if step_id not in position:
                    issues.append({"kind": "missing_from_order", "step": step_id,
                                   "detail": f"'{step_id}' is missing from order"})
            for step_id, deps in graph.items():
                for dep in deps:
                    if dep in position and step_id in position \
                            and position[dep] > position[step_id]:
                        issues.append({
                            "kind": "order_violation", "step": step_id,
                            "detail": f"'{step_id}' runs before its dependency '{dep}'"})

    clean_graph = {n: [d for d in deps if d in graph and d != n]
                   for n, deps in graph.items()}
    levels = topological_levels(clean_graph) if not cycle else []
    dependents = defaultdict(list)
    for node, deps in clean_graph.items():
        for dep in deps:
            dependents[dep].append(node)

    return {
        "verdict": "READY" if not issues else "BLOCKED",
        "issues": issues,
        "step_count": len(graph),
        "levels": levels,
        "critical_path": critical_path(clean_graph, levels),
        "roots": sorted(n for n, deps in clean_graph.items() if not deps),
        "leaves": sorted(n for n in clean_graph if not dependents[n]),
    }


def render(report):
    lines = [f"Verdict: {report['verdict']}  ({report['step_count']} steps)"]
    for issue in report["issues"]:
        lines.append(f"  [{issue['kind']}] {issue['detail']}")
    if report["levels"]:
        lines.append("Parallel levels:")
        for i, level in enumerate(report["levels"]):
            lines.append(f"  level {i}: {', '.join(level)}")
        lines.append("Critical path: " + " -> ".join(report["critical_path"]))
    return "\n".join(lines)


def main(argv):
    args = [a for a in argv[1:] if a != "--json"]
    if len(args) != 1:
        print("usage: plan_dependency_check.py <plan.json> [--json]",
              file=sys.stderr)
        return 2
    try:
        with open(args[0], encoding="utf-8") as f:
            plan = json.load(f)
        report = check(plan)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if "--json" in argv:
        print(json.dumps(report, indent=2))
    else:
        print(render(report))
    return 0 if report["verdict"] == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
