"""The last validation label must have matured before model choice."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import duckdb
import numpy as np
import pytest

from cascade import modeling


def row(stamp, value):
    return dict(airport="DEN", cutoff=stamp, target_rate=value, target_n=2,
                label_available_at=stamp + timedelta(hours=14))


def control_rows(pending):
    rows = [row(datetime(2023, 1, 3) + timedelta(hours=i), .5) for i in range(145)]
    rows += [row(datetime(2023, 8, 15), .5), row(datetime(2023, 9, 15), 0)]
    # Available at exactly midnight and later in the test period.
    rows += [row(datetime(2023, 9, 30, hour), pending) for hour in (10, 12, 23)]
    return rows + [row(datetime(2023, 10, 1), .5)]


def test_tuning_and_family_ignore_pending_validation_outcomes(monkeypatch, tmp_path):
    # Fixed predictors isolate selection from fitting randomness. The three
    # pending labels reverse both winners if even the eligibility rule leaks.
    def candidate(_rows, _airports, params):
        prediction = float(params["max_iter"] == 180)
        return SimpleNamespace(predict=lambda x: np.full(len(x), prediction))

    def forecasts(_train, test, *_):
        return ({name: np.full(len(test), float(name != "seasonal")) for name in modeling.MODELS},
                {name: 0 for name in modeling.MODELS}, 0)

    monkeypatch.setattr(modeling, "train_tabular", candidate)
    monkeypatch.setattr(modeling, "fit_predict", forecasts)
    db = tmp_path / "test.duckdb"
    predictions = []
    for value in (0, 1):
        monkeypatch.setattr(modeling, "load_rows", lambda _con: control_rows(value))
        report = modeling.run(db, tmp_path)
        assert report["selected_params"]["max_iter"] == 120
        assert report["selected_model"] == "seasonal"
        assert [f["withheld_pending"] for f in report["folds"]] == [0, 3, 0]
        assert [f["evaluation_rows"] for f in report["folds"]] == [1, 1, 1]
        assert all(c["folds"][1]["test_n"] == 1 for c in report["tuning"])
        assert all(datetime.fromisoformat(f["max_evaluation_label_available_at"]) < modeling.SELECTION_LOCK
                   for f in report["folds"] if f["split"] == "validation")
        with duckdb.connect(str(db), read_only=True) as con:
            predictions.append(con.execute("select * from predictions order by cutoff, model").fetchall())
    assert len(predictions[0]) == 15
    assert predictions[0] == predictions[1]


def test_zero_eligible_validation_rows_preserve_prior_predictions(tmp_path, monkeypatch):
    db = tmp_path / "test.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("create table predictions as select 42 as retained")
        with pytest.raises(ValueError, match="Empty"):
            modeling.persist_predictions(con, [])
    rows = [r for r in control_rows(1) if r["cutoff"] != datetime(2023, 9, 15)]
    monkeypatch.setattr(modeling, "load_rows", lambda _con: rows)
    with pytest.raises(ValueError, match="validation_september"):
        modeling.run(db, tmp_path)
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("select * from predictions").fetchall() == [(42,)]
    assert not (tmp_path / "model_evaluation.json").exists()


@pytest.mark.parametrize("hours", [None, -1, 0, 13])
def test_missing_or_early_maturity_refuses_selection(hours):
    stamp = datetime(2023, 9, 30)
    r = row(stamp, 0)
    r["label_available_at"] = None if hours is None else stamp + timedelta(hours=hours)
    with pytest.raises(ValueError, match="label timestamp"):
        modeling.availability_audit([r])
