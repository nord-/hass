"""Run the spike on the cached data and write `.cache/report.md`.

Run from the repo root after `fetch`: `python -m tools.heat_pump_spike.analyse`.
"""
import json
import os
import sys
from datetime import datetime

from tools.heat_pump_spike.fetch import CACHE
from tools.heat_pump_spike.model import add_deltas, build_days, report, switch_on_fractions


def _read(name):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    stats = _read("stats.json")
    switch = _read("switch.json")
    changes = [(datetime.fromisoformat(t), s) for t, s in switch["changes"]]
    fractions = switch_on_fractions(changes, end=datetime.fromisoformat(switch["fetched_at"]))
    days = build_days(stats, fractions)
    add_deltas(days)
    text = report(days, horizon=_read("forecast_horizon.json"))
    with open(os.path.join(CACHE, "report.md"), "w", encoding="utf-8") as f:
        f.write(text)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
