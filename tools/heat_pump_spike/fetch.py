"""Fetch the spike's input from Home Assistant into `.cache/` (read-only).

Run from the repo root: `python -m tools.heat_pump_spike.fetch`.
Needs `HA_TOKEN` (a long-lived access token) in the environment.
"""
import asyncio
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import websockets

from tools.heat_pump_spike.model import (
    COMPRESSOR, KITCHEN, LAUNDRY, LIVING, OUTDOOR, PRICE, PV, SWITCH_START, TZ,
)

HOST = "hassio.local:8123"
START = datetime(2025, 10, 30, tzinfo=TZ)
CHUNK = timedelta(days=30)
IDS = (OUTDOOR, LAUNDRY, KITCHEN, LIVING, COMPRESSOR, PV, PRICE)
SWITCH = "switch.varmepumpen_a"
WEATHER = "weather.smhi_home"
CACHE = os.path.join(os.path.dirname(__file__), ".cache")


def _token():
    return os.environ["HA_TOKEN"]


async def fetch_statistics(end):
    stats = {i: [] for i in IDS}
    async with websockets.connect(f"ws://{HOST}/api/websocket", max_size=2 ** 26) as ws:
        await ws.recv()
        await ws.send(json.dumps({"type": "auth", "access_token": _token()}))
        await ws.recv()
        msg_id = 0
        for statistic_id in IDS:
            start = START
            while start < end:
                stop = min(start + CHUNK, end)
                msg_id += 1
                await ws.send(json.dumps({
                    "id": msg_id,
                    "type": "recorder/statistics_during_period",
                    "start_time": start.isoformat(),
                    "end_time": stop.isoformat(),
                    "statistic_ids": [statistic_id],
                    "period": "hour",
                    "types": ["mean", "min", "max", "state"],
                }))
                reply = json.loads(await ws.recv())
                stats[statistic_id] += reply["result"].get(statistic_id, [])
                start = stop
            print(statistic_id, len(stats[statistic_id]), file=sys.stderr)
    return stats


def _get(path, body=None):
    request = urllib.request.Request(
        f"http://{HOST}{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def fetch_switch(end):
    query = urllib.parse.urlencode({
        "end_time": end.isoformat(), "filter_entity_id": SWITCH,
        "minimal_response": "", "no_attributes": "",
    })
    history = _get(f"/api/history/period/{urllib.parse.quote(SWITCH_START.isoformat())}?{query}")
    rows = history[0] if history else []
    changes = [[r.get("last_changed") or r.get("lu"), r["state"]] for r in rows]
    print(SWITCH, len(changes), file=sys.stderr)
    return changes


def fetch_horizon(now):
    horizon = {"fetched_at": now.isoformat()}
    for kind in ("hourly", "daily"):
        reply = _get("/api/services/weather/get_forecasts?return_response",
                     {"entity_id": WEATHER, "type": kind})
        forecast = reply["service_response"][WEATHER]["forecast"]
        horizon[kind] = {"first": forecast[0]["datetime"], "last": forecast[-1]["datetime"]}
    print("forecast horizon", horizon, file=sys.stderr)
    return horizon


def _write(name, data):
    with open(os.path.join(CACHE, name), "w", encoding="utf-8") as f:
        json.dump(data, f)


def main():
    os.makedirs(CACHE, exist_ok=True)
    now = datetime.now(TZ)
    end = datetime.combine(now.date(), datetime.min.time(), TZ)
    _write("stats.json", asyncio.run(fetch_statistics(end)))
    _write("switch.json", {"fetched_at": now.isoformat(), "changes": fetch_switch(now)})
    _write("forecast_horizon.json", fetch_horizon(now))


if __name__ == "__main__":
    main()
