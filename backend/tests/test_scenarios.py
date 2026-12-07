"""The scenario test and the scale benchmark, run small: output shape, and every method's plans are sane."""
import json

import pytest

from scripts import scale, scenarios


@pytest.fixture(autouse=True)
def no_saved_files(monkeypatch, tmp_path):
    """Never overwrite the saved results."""
    monkeypatch.setattr(scenarios, "RESULTS_JSON", tmp_path / "scenario_results.json")
    monkeypatch.setattr(scenarios, "RESULTS_MD", tmp_path / "scenario_results.md")
    monkeypatch.setattr(scale, "RESULTS_JSON", tmp_path / "scale_results.json")
    monkeypatch.setattr(scale, "RESULTS_MD", tmp_path / "scale_results.md")


def test_every_method_makes_a_sane_plan():
    keys = [m[0] for m in scenarios.METHODS]
    for sc, res in scenarios.run_with_plans(4, [7, 8]):
        assert list(res) == keys
        arrivals = {}
        for key, r in res.items():
            assert scenarios.check_plan(sc, r) == [], (sc["n"], key)
            assert 0 <= r["kept"] <= r["jobs"] == len(sc["jobs"])
            assert r["idle_hours"] >= 0 and r["late_minutes"] >= 0 and r["cost"] > 0
            arrivals[key] = r["arrival"]
        # Same source rule, same part arrival; re-planning never leaves the bay idle longer than freezing it.
        assert arrivals["fastest_frozen"] == arrivals["fastest_replan"]
        assert res["fastest_replan"]["idle_hours"] <= res["fastest_frozen"]["idle_hours"]
        assert res["usual"]["source"] == sc["suppliers"][0]["source"]
        known = [o["eta"] for o in sc["sisters"] + sc["suppliers"] if o["eta"] is not None]
        if known:
            chosen = next(o for o in sc["sisters"] + sc["suppliers"] if o["source"] == res["fastest_replan"]["source"])
            assert chosen["eta"] == min(known)


def test_seed_7_still_gives_the_original_stalls():
    """The baselines were added without changing the original two columns."""
    r = scenarios.run(n=3, seed=7, write=False)
    assert r["per_scenario"][0]["usual_source"] == "Supplier A" and r["per_scenario"][0]["mp_source"] == "Sister store B"
    assert r["per_scenario"][0]["usual_idle_h"] == 5.0 and r["per_scenario"][0]["mp_idle_h"] == 0.5


def test_scenario_output_shape(tmp_path):
    r = scenarios.run(n=2, seeds=[7, 9], write=True)
    assert r["scenarios"] == 4 and r["seeds"] == [7, 9] and r["seed"] == "7, 9"
    assert r["table_markdown"].startswith("| Measure (4 stalls, seeds 7, 9) | Usual way | Fastest source, no re-plan |")
    # What the Trust screen and Reports read is still there
    for key in ("usual", "missing_piece"):
        assert {"idle_hours", "promises_kept", "avg_cost", "blind_orders"} <= set(r[key])
    assert {"avg_plan_seconds", "max_plan_seconds"} <= set(r["missing_piece"])
    for row in r["per_scenario"]:
        assert {"n", "seed", "usual_source", "mp_source", "usual_idle_h", "mp_idle_h", "usual_cost", "mp_cost"} <= set(row)
        assert set(row["methods"]) == {m[0] for m in scenarios.METHODS}
    for key, m in r["methods"].items():
        assert 0 <= m["promises_kept"] <= 1 and m["late_minutes_per_stall"] >= 0
        if m["day"] == "replan":
            assert m["plans"] == 4 and 0 <= m["proven_optimal"] <= 4 and m["max_plan_seconds"] >= m["avg_plan_seconds"] > 0
        else:
            assert "avg_plan_seconds" not in m
    saved = json.loads(scenarios.RESULTS_JSON.read_text(encoding="utf-8"))
    assert saved["scenarios"] == 4 and "per_scenario" in saved
    md = scenarios.RESULTS_MD.read_text(encoding="utf-8")
    assert "## Reading" in md and "Missing Piece against each baseline" in md


def test_quick_cli_run_does_not_overwrite_saved_results():
    scenarios.main(["--count", "1", "--seeds", "3"])
    assert not scenarios.RESULTS_JSON.exists()


def test_scale_output_shape():
    r = scale.run(sizes=[2, 4], days=2, write=True, time_limit=2.0, long_limit=2.0, long_days=1)
    assert [row["bays"] for row in r["rows"]] == [2, 4]
    for row in r["rows"]:
        assert row["days"] == len(row["runs"]) == 2
        assert row["optimal"] + row["feasible_only"] + row["no_plan"] == 2
        assert 0 < row["median_seconds"] <= row["max_seconds"]
        assert all(x["jobs"] > 0 for x in row["runs"])
    assert r["table_markdown"].startswith("| Bays |")
    assert json.loads(scale.RESULTS_JSON.read_text(encoding="utf-8"))["sizes"] == [2, 4]
