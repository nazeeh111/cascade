"""Inspect a two-hour historical forecast independently of the training stack."""
from datetime import datetime, timedelta, timezone
from math import isclose
from pathlib import Path
import json


def load_replay():
    # The wheel includes the exact tracked public data, with no generated copy
    # in an editable checkout.
    bundled = Path(__file__).with_name("replay.json")
    source = Path(__file__).resolve().parents[1] / "web/dist/data/replay.json"
    return json.loads((bundled if bundled.is_file() else source).read_bytes())


def _utc(value):
    dt = datetime.fromisoformat(value)
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc))


def _iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


def _rate(value, count):
    if value is None and count == 0:
        return None
    if type(value) not in (float, int) or not 0 <= value <= 1 or not count:
        raise ValueError("A scheduled departure window needs a rate in [0, 1]. Empty windows need null.")
    return value


def receipt(data, day, cutoff, airport, *, outcomes=False):
    """One selected airport and the eight-airport denominator, never a day total."""
    days = {item["date"]: item for item in data["days"]}
    if day not in days:
        raise ValueError("Choose a recorded UTC day from " + ", ".join(sorted(days)))
    start = f"{day}T{cutoff}:00Z"
    frames = [f for f in days[day]["frames"] if f["cutoff"] == start]
    if len(frames) != 1:
        raise ValueError("Choose one recorded hourly UTC cutoff, for example 16:00")
    at = _utc(start)
    airports = {a["airport"] for a in data["airports"]}
    if airport not in airports:
        raise ValueError("Choose a study airport from " + ", ".join(sorted(airports)))
    records = frames[0]["airports"]
    if len(records) != len(airports) or {row["airport"] for row in records} != airports:
        raise ValueError("Each airport must appear exactly once in the selected frame")
    if any(type(r["scheduled"]) is not int or r["scheduled"] < 0 for r in records):
        raise ValueError("Invalid scheduled departure denominator")
    total = sum(r["scheduled"] for r in records)
    expected = 0
    actual = 0
    rows = []
    for r in records:
        n = r["scheduled"]
        forecast = _rate(r["prediction"], n)
        expected += n * forecast if n else 0
        row = {"airport": r["airport"], "scheduled": n, "forecast_rate": forecast}
        for key in ("weather_available_at", "max_event_available_at"):
            available = _utc(r[key]) if r[key] is not None else None
            if available and available > at:
                raise ValueError("Future observation in the selected forecast")
            row[key] = _iso(available) if available else None
        if outcomes:
            final = _rate(r["target_rate"], n)
            mature = _utc(r["label_available_at"])
            if mature < at + timedelta(hours=14):
                raise ValueError("Outcome timestamp violates the 14-hour maturity rule")
            count = round(n * final) if n else None
            if n and not isclose(n * final, count, abs_tol=1e-8, rel_tol=0):
                raise ValueError("The disruption rate disagrees with the departure denominator")
            actual += count or 0
            error = (final - forecast) * 100 if n else None
            row.update(final_rate=final, disrupted=count, difference_pp=error,
                       contribution_pp=error * n / total if n else None,
                       label_available_at=_iso(mature) if n else None)
        rows.append(row)
    network = {"scheduled": total, "forecast_rate": expected / total if total else None}
    if outcomes:
        network.update(final_rate=actual / total if total else None, disrupted=actual if total else None,
                       difference_pp=(actual - expected) * 100 / total if total else None)
    meta = data["meta"]
    return {
        "schema": "cascade.replay.v1", "mode": "outcome" if outcomes else "forecast",
        "cutoff": start, "end_exclusive": _iso(at + timedelta(hours=2)), "selected_airport": airport,
        "model_run": meta["model_run"], "source_snapshot": meta["source_snapshot"],
        "network": network, "airports": rows,
    }
