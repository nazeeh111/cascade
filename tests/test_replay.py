"""Independent arithmetic and disclosure checks on the tracked held-out cells."""
import json
import subprocess
import sys
from datetime import datetime
from fractions import Fraction

import pytest

from cascade.replay import load_replay, receipt


def test_every_window_reconciles_and_no_departures_is_missing():
    data = load_replay()
    scheduled = empty = frames = 0
    for day in data["days"]:
        for frame in day["frames"]:
            args = data, day["date"], frame["cutoff"][11:16], "DEN"
            forecast = receipt(*args)
            current = receipt(*args, outcomes=True)
            assert forecast["cutoff"] == current["cutoff"] == frame["cutoff"]
            assert "final_rate" not in forecast["network"]
            cells = frame["airports"]
            denominator = sum(r["scheduled"] for r in cells)
            forecast_sum = sum(Fraction(str(r["prediction"])) * r["scheduled"] for r in cells if r["scheduled"])
            actual = sum(round(r["target_rate"] * r["scheduled"]) for r in cells if r["scheduled"])
            for before, after in zip(forecast["airports"], current["airports"], strict=True):
                assert not {"disrupted", "final_rate", "difference_pp", "contribution_pp", "label_available_at"} & before.keys()
                assert before.items() <= after.items()
                for field in ("weather_available_at", "max_event_available_at"):
                    assert not before[field] or datetime.fromisoformat(before[field]) <= datetime.fromisoformat(frame["cutoff"])
                if after["scheduled"]:
                    scheduled += 1
                    assert after["disrupted"] / after["scheduled"] == pytest.approx(after["final_rate"])
                else:
                    empty += 1
                    assert after["final_rate"] is after["forecast_rate"] is after["disrupted"] is None
                    assert after["difference_pp"] is after["contribution_pp"] is after["label_available_at"] is None
            network = current["network"]
            assert network["scheduled"] == denominator
            if denominator:
                assert network["disrupted"] == actual
                delta = float(100 * (actual - forecast_sum) / denominator)
                assert network["difference_pp"] == pytest.approx(delta)
                assert sum(r["contribution_pp"] for r in current["airports"] if r["scheduled"]) == pytest.approx(delta)
            else:
                assert network["disrupted"] is network["difference_pp"] is network["forecast_rate"] is None
            frames += 1
    assert (frames, scheduled, empty) == (96, 593, 175)


def test_cli_is_self_contained_and_returns_the_den_window():
    cmd = [sys.executable, "-S", "-m", "cascade.cli", "replay"]
    forecast = json.loads(subprocess.check_output(cmd))
    assert forecast["mode"] == "forecast"
    assert forecast["selected_airport"] == "DEN"
    revealed = json.loads(subprocess.check_output([*cmd, "--outcomes"]))
    den = next(r for r in revealed["airports"] if r["airport"] == "DEN")
    assert (den["scheduled"], den["disrupted"]) == (28, 15)
    assert den["contribution_pp"] == pytest.approx(3.20649305175)
    assert den["label_available_at"] == "2023-10-20T06:00:00Z"
    assert revealed["network"]["disrupted"] == 102
    invalid = subprocess.run([*cmd, "--cutoff", "16:15"], capture_output=True)
    assert invalid.returncode == 2 and invalid.stdout == b""
    assert b"hourly UTC" in invalid.stderr


@pytest.mark.parametrize("update", [
    {"scheduled": -1}, {"scheduled": True}, {"prediction": None},
    {"target_rate": .87654}, {"airport": "DEN"},
    {"weather_available_at": "2023-10-19T16:00:01Z"},
    {"label_available_at": "2023-10-20T05:59:59Z"},
])
def test_contradictory_receipts_refuse_instead_of_renormalizing(update):
    data = load_replay()
    day = next(d for d in data["days"] if d["date"] == "2023-10-19")
    day["frames"][16]["airports"][0].update(update)
    with pytest.raises(ValueError):
        receipt(data, day["date"], "16:00", "DEN", outcomes=True)
