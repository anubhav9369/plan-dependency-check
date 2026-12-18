import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from plan_dependency_check import check, find_cycle, render  # noqa: E402


def plan(*steps, order=None):
    p = {"steps": [{"id": sid, "depends_on": list(deps)} for sid, deps in steps]}
    if order is not None:
        p["order"] = order
    return p


def kinds(report):
    return [i["kind"] for i in report["issues"]]


def test_clean_plan_is_ready():
    r = check(plan(("a", []), ("b", ["a"])))
    assert r["verdict"] == "READY" and r["issues"] == []


def test_parallel_levels_and_critical_path():
    r = check(plan(("fetch", []), ("sum", ["fetch"]), ("draft", ["sum"]),
                   ("check", ["sum"]), ("pub", ["draft", "check"])))
    assert r["levels"] == [["fetch"], ["sum"], ["check", "draft"], ["pub"]]
    assert len(r["critical_path"]) == 4
    assert r["critical_path"][0] == "fetch" and r["critical_path"][-1] == "pub"
    assert r["roots"] == ["fetch"] and r["leaves"] == ["pub"]


def test_missing_dependency_blocks():
    r = check(plan(("a", ["ghost"])))
    assert r["verdict"] == "BLOCKED"
    assert kinds(r) == ["missing_dependency"]


def test_self_dependency_blocks():
    r = check(plan(("a", ["a"])))
    assert "self_dependency" in kinds(r) and r["verdict"] == "BLOCKED"


def test_cycle_reported_as_path():
    r = check(plan(("a", ["b"]), ("b", ["a"]), ("c", [])))
    assert "cycle" in kinds(r)
    detail = next(i["detail"] for i in r["issues"] if i["kind"] == "cycle")
    assert "a" in detail and "b" in detail and "->" in detail
    assert r["levels"] == []  # no levels promised for a cyclic plan


def test_duplicate_id_blocks():
    r = check({"steps": [{"id": "a"}, {"id": "a"}]})
    assert "duplicate_id" in kinds(r)


def test_order_violation_blocks():
    r = check(plan(("a", []), ("b", ["a"]), order=["b", "a"]))
    assert kinds(r) == ["order_violation"]


def test_order_unknown_missing_and_duplicate():
    r = check(plan(("a", []), ("b", []), order=["a", "a", "zzz"]))
    assert set(kinds(r)) == {"duplicate_in_order", "unknown_in_order",
                             "missing_from_order"}


def test_valid_order_passes():
    r = check(plan(("a", []), ("b", ["a"]), ("c", ["a"]),
                   order=["a", "c", "b"]))
    assert r["verdict"] == "READY"


def test_empty_plan_is_ready_with_no_levels():
    r = check({"steps": []})
    assert r["verdict"] == "READY" and r["levels"] == []
    assert r["critical_path"] == []


def test_find_cycle_none_for_dag_and_path_for_cycle():
    assert find_cycle({"a": [], "b": ["a"]}) is None
    cycle = find_cycle({"a": ["b"], "b": ["c"], "c": ["b"]})
    assert cycle[0] == cycle[-1] and set(cycle) == {"b", "c"}


def test_sample_plan_file_is_ready_and_renders():
    path = os.path.join(os.path.dirname(__file__), "..",
                        "examples", "sample-plan.json")
    with open(path, encoding="utf-8") as f:
        r = check(json.load(f))
    assert r["verdict"] == "READY" and r["step_count"] == 5
    text = render(r)
    assert "READY" in text and "Critical path" in text
