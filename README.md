# plan-dependency-check

Validate the dependency graph of an inspectable agent plan **before** a human
approves it. A plan can read beautifully and still be unexecutable: a step
depends on a step that does not exist, two steps wait on each other, or the
proposed run order starts a step before its input exists. This checker catches
that from the plan JSON alone — it inspects the plan, it never runs it.

Part of a series of small tools for trustworthy, human-in-the-loop agent plans
(inspectable plans → approve / refine / reject → sandboxed, logged execution).

## What it checks

- **Unique ids** — duplicate step ids and steps with no id.
- **Real dependencies** — every `depends_on` entry must name an existing step;
  self-dependencies are flagged separately.
- **No cycles** — a cycle is reported as an explicit path, e.g.
  `draft -> review -> draft`, so the reviewer sees exactly what to break.
- **Order sanity** (when the plan carries an `order` list) — unknown or
  duplicated entries, steps missing from the order, and any step scheduled
  before one of its dependencies.
- **Shape of the work** — parallel levels (steps that can run at the same
  time), the critical path (longest chain, the floor on total run time),
  roots, and leaves.

Verdict is `READY` only when there are zero issues; otherwise `BLOCKED` with
every issue named. Nothing is silently dropped or repaired.

## Usage

```bash
python3 plan_dependency_check.py examples/sample-plan.json
python3 plan_dependency_check.py examples/sample-plan.json --json
```

Exit code `0` when READY, `1` when BLOCKED, `2` on unreadable input — so it
drops straight into a pre-approval gate or CI step.

## Plan shape

```json
{
  "steps": [
    {"id": "fetch-sources", "depends_on": []},
    {"id": "summarise", "depends_on": ["fetch-sources"]},
    {"id": "draft", "depends_on": ["summarise"]},
    {"id": "fact-check", "depends_on": ["summarise"]},
    {"id": "publish", "depends_on": ["draft", "fact-check"]}
  ],
  "order": ["fetch-sources", "summarise", "draft", "fact-check", "publish"]
}
```

`order` is optional; without it only the graph itself is validated.

## Tests

```bash
python3 -m pytest tests/ -q
```

Pure standard library. No dependencies, no network, no execution of the plan.
