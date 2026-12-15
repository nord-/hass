"""Tests for python_scripts/heating_plan.py, run in the python_script sandbox mirror."""

import datetime as dt
import json
import pathlib
from zoneinfo import ZoneInfo

import pytest

from ha_sandbox import FakeState, run_script

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = str(ROOT / "python_scripts" / "heating_plan.py")
FIXTURE = ROOT / "tests" / "fixtures" / "prices_2026-11-19.json"
LOCAL = ZoneInfo("Europe/Stockholm")
UTC = dt.timezone.utc

PRICE_ENTITY = "sensor.nordpool_kwh_se3_sek_3_095_0"
DEFAULT_HELPERS = {
    "input_number.heating_block_cold": "4",
    "input_number.heating_block_chilly": "8",
    "input_number.heating_block_mild": "10",
    "input_number.heating_block_warm": "12",
    "input_number.heating_min_pause": "2",
    "input_number.heating_min_excess": "0.1",
    "input_number.heating_laundry_full_p10": "22.0",
    "input_number.heating_kitchen_floor_p10": "21.0",
}


def fixture_prices():
    """The fixture as the state machine holds it: aware datetime objects."""
    with open(FIXTURE, encoding="utf8") as fil:
        raw = json.load(fil)
    return [
        {
            "start": dt.datetime.fromisoformat(e["start"]),
            "end": dt.datetime.fromisoformat(e["end"]),
            "value": e["value"],
        }
        for e in raw
    ]


def contiguous_quarters(first_start, count, value=1.0):
    """`count` contiguous 15-minute entries from the aware datetime `first_start`."""
    # Step in UTC: aware arithmetic in a zone ignores DST jumps.
    first_start = first_start.astimezone(UTC)
    step = dt.timedelta(minutes=15)
    out = []
    for i in range(count):
        start = first_start + step * i
        out.append({"start": start, "end": start + step, "value": value})
    return out


def make_states(prices=None, laundry="22.5", kitchen="22.0", helpers=None,
                slot_a="", slot_b=""):
    prices = fixture_prices() if prices is None else prices
    states = {
        PRICE_ENTITY: FakeState("1.5", {"raw_tomorrow": prices}),
        "sensor.tvattstugan_p10_24h": FakeState(laundry),
        "sensor.koket_p10_24h": FakeState(kitchen),
        "input_text.heating_plan_a": FakeState(slot_a),
        "input_text.heating_plan_b": FakeState(slot_b),
    }
    merged = dict(DEFAULT_HELPERS)
    merged.update(helpers or {})
    for entity_id, value in merged.items():
        states[entity_id] = FakeState(value)
    return states


def make_forecast(temps, start_utc="2026-11-20T23:00:00+00:00"):
    first = dt.datetime.fromisoformat(start_utc)
    return [
        {"datetime": (first + dt.timedelta(hours=i)).isoformat(), "temperature": t}
        for i, t in enumerate(temps)
    ]


def parse_plan(value):
    """Split a plan string into (date, blocks, info)."""
    head, info_text = value.split("|")
    date, blocks_text = head.split(" ", 1)
    blocks = [b for b in blocks_text.split(",") if b]
    info = dict(piece.split("=") for piece in info_text.split(";"))
    return date, blocks, info


def run(states, forecast, now=None):
    return run_script(SCRIPT, states, {"forecast": forecast}, now)


def day(temp):
    return make_forecast([temp] * 24)


def planned(result):
    """The single written call as (entity_id, parsed plan)."""
    assert result.exception is None
    assert len(result.service_calls) == 1
    domain, service, data, _ = result.service_calls[0]
    assert (domain, service) == ("input_text", "set_value")
    return data["entity_id"], parse_plan(data["value"])


def info_of(result):
    return planned(result)[1][2]


def test_script_compiles():
    result = run(make_states(), day(-2.5))
    assert result.compile_errors == []
    assert result.exception is None


def test_budget_at_anchor():
    entity, (date, blocks, info) = planned(run(make_states(), day(-2.5)))
    assert entity == "input_text.heating_plan_a"
    assert date == "2026-11-21"
    assert (info["t"], info["c"], info["b"], info["p"]) == ("-2.5", "1.00", "8.00", "2.00")
    assert info["l"] == "22.50"
    assert info["k"] == "22.00"


def test_budget_between_anchors():
    info = info_of(run(make_states(), day(0.0)))
    assert info["b"] == "9.00"


def test_budget_outside_anchors():
    assert info_of(run(make_states(), day(-10.0)))["b"] == "4.00"
    assert info_of(run(make_states(), day(10.0)))["b"] == "12.00"


def test_coldest_six_hours():
    info = info_of(run(make_states(), make_forecast([3.0] * 18 + [-7.0] * 6)))
    assert (info["t"], info["b"]) == ("-7.0", "4.25")


def test_laundry_correction():
    info = info_of(run(make_states(laundry="21.5"), day(-2.5)))
    assert (info["c"], info["b"]) == ("0.50", "4.00")
    info = info_of(run(make_states(laundry="21.0"), day(-2.5)))
    assert (info["c"], info["b"]) == ("0.00", "0.00")
    info = info_of(run(make_states(laundry="22.0"), day(-2.5)))
    assert info["c"] == "1.00"
    result = run(make_states(laundry="21.1"), day(-2.5))
    _, (_, blocks, info) = planned(result)
    assert (info["c"], info["b"]) == ("0.10", "0.75")
    assert blocks == []


def test_kitchen_floor():
    assert info_of(run(make_states(kitchen="20.9"), day(-2.5)))["c"] == "0.00"
    assert info_of(run(make_states(kitchen="21.0"), day(-2.5)))["c"] == "1.00"


def test_quarter_rounding_epsilon():
    states = make_states(laundry="21.9", helpers={"input_number.heating_block_chilly": "2.5"})
    assert info_of(run(states, day(-2.5)))["b"] == "2.25"


@pytest.mark.parametrize("pause", ["0", "unknown", "abc", None])
def test_helper_defaults_pause(pause):
    helpers = {"input_number.heating_min_pause": pause}
    states = make_states(helpers=helpers if pause is not None else None)
    if pause is None:
        del states["input_number.heating_min_pause"]
    assert info_of(run(states, day(-2.5)))["p"] == "2.00"


@pytest.mark.parametrize("excess", ["0", "unknown", "abc", None])
def test_helper_defaults_excess(excess):
    helpers = {"input_number.heating_min_excess": excess}
    states = make_states(helpers=helpers if excess is not None else None)
    if excess is None:
        del states["input_number.heating_min_excess"]
    assert info_of(run(states, day(-2.5)))["e"] == "0.20"


def test_excess_helper_decides_what_is_worth_blocking():
    """2026-11-22: the evening plateau is about 0.4 kr above the 12 h after it."""
    with open(FIXTURE.parent / "prices_2026-11-22.json", encoding="utf8") as fil:
        raw = json.load(fil)
    prices = [{"start": dt.datetime.fromisoformat(e["start"]),
               "end": dt.datetime.fromisoformat(e["end"]),
               "value": e["value"]} for e in raw]
    forecast = make_forecast([-1.7] * 24, "2026-11-21T23:00:00+00:00")
    now = dt.datetime(2026, 11, 21, 13, 30, tzinfo=LOCAL)

    def plan_with(excess):
        states = make_states(prices=prices, helpers={"input_number.heating_min_excess": excess})
        _, blocks, info = planned(run(states, forecast, now))[1]
        return blocks, info["e"]

    assert plan_with("0.2") == (["14:30-22:45"], "0.20")
    assert plan_with("0.4") == ([], "0.40")


def test_pause_helper():
    states = make_states(helpers={"input_number.heating_min_pause": "3.1"})
    assert info_of(run(states, day(-2.5)))["p"] == "3.00"
    states = make_states(helpers={"input_number.heating_min_pause": "0.1"})
    assert info_of(run(states, day(-2.5)))["p"] == "0.25"


def test_helper_defaults_thresholds_and_anchors():
    states = make_states(laundry="21.5", kitchen="20.9", helpers={
        "input_number.heating_laundry_full_p10": "0",
        "input_number.heating_kitchen_floor_p10": "0",
    })
    info = info_of(run(states, day(-2.5)))
    assert info["c"] == "0.00"
    states = make_states(laundry="21.5", helpers={"input_number.heating_laundry_full_p10": "0"})
    assert info_of(run(states, day(-2.5)))["c"] == "0.50"
    states = make_states(helpers={"input_number.heating_block_chilly": "0"})
    assert info_of(run(states, day(-2.5)))["b"] == "0.00"
    states = make_states(helpers={"input_number.heating_block_chilly": "unavailable"})
    assert info_of(run(states, day(-2.5)))["b"] == "8.00"


def _without_raw_tomorrow(states):
    states[PRICE_ENTITY] = FakeState("1.5", {})
    return states


def _price_gap():
    prices = fixture_prices()
    del prices[40]
    return make_states(prices=prices)


def _price_none():
    prices = fixture_prices()
    prices[10]["value"] = None
    return make_states(prices=prices)


@pytest.mark.parametrize("label, states, forecast", [
    ("17 entries", make_states(), make_forecast([0.0] * 17)),
    ("no forecast key", make_states(), None),
    ("forecast string", make_states(), "oops"),
    ("laundry unavailable", make_states(laundry="unavailable"), day(0.0)),
    ("kitchen unknown", make_states(kitchen="unknown"), day(0.0)),
    ("kitchen abc", make_states(kitchen="abc"), day(0.0)),
    ("no raw_tomorrow", _without_raw_tomorrow(make_states()), day(0.0)),
    ("price gap", _price_gap(), day(0.0)),
    ("price None", _price_none(), day(0.0)),
])
def test_missing_inputs_write_nothing(label, states, forecast):
    if forecast is None:
        result = run_script(SCRIPT, states, {})
    else:
        result = run(states, forecast)
    assert result.exception is None
    assert result.service_calls == []
    assert result.errors


def test_prices_for_wrong_day():
    yesterday = [
        {"start": e["start"] - dt.timedelta(days=1), "end": e["end"] - dt.timedelta(days=1),
         "value": e["value"]}
        for e in fixture_prices()
    ]
    result = run(make_states(prices=yesterday), day(0.0))
    assert result.exception is None
    assert result.service_calls == []
    assert result.errors


def test_forecast_window():
    # 58 hourly entries from today 14:00 local (13:00 UTC): 10 before tomorrow,
    # 24 inside tomorrow, 24 inside the next day.
    temps = [-20.0] * 10 + [-2.5] * 24 + [-20.0] * 24
    forecast = make_forecast(temps, start_utc="2026-11-20T13:00:00+00:00")
    assert len(forecast) == 58
    info = info_of(run(make_states(), forecast))
    assert (info["t"], info["n"], info["b"]) == ("-2.5", "-20.0", "4.00")


def test_next_day_colder_sets_the_limit():
    info = info_of(run(make_states(), make_forecast([0.0] * 24 + [-4.9] * 24)))
    assert (info["t"], info["n"], info["b"]) == ("0.0", "-4.9", "6.00")


def test_next_day_warmer_keeps_the_limit():
    info = info_of(run(make_states(), make_forecast([-4.9] * 24 + [0.0] * 24)))
    assert (info["t"], info["n"], info["b"]) == ("-4.9", "0.0", "6.00")


def test_next_day_twenty_hours_is_enough():
    info = info_of(run(make_states(), make_forecast([0.0] * 24 + [-4.9] * 20)))
    assert (info["n"], info["b"]) == ("-4.9", "6.00")


def test_next_day_short_is_ignored_silently():
    result = run(make_states(), make_forecast([0.0] * 24 + [-10.0] * 17))
    info = info_of(result)
    assert (info["n"], info["b"]) == ("na", "9.00")
    assert result.errors == []


def test_next_day_window_ends_at_its_midnight():
    info = info_of(run(make_states(), make_forecast([0.0] * 24 + [-1.0] * 24 + [-20.0] * 10)))
    assert (info["n"], info["b"]) == ("-1.0", "8.50")


def test_next_day_negative_zero():
    info = info_of(run(make_states(), make_forecast([5.0] * 24 + [-0.04] * 24)))
    assert (info["n"], info["b"]) == ("0.0", "8.75")


def test_next_day_window_on_dst_day():
    # Planned day Saturday 2027-03-27 (24 h), next day Sunday 2027-03-28 (23 h).
    prices = contiguous_quarters(dt.datetime(2027, 3, 27, tzinfo=LOCAL), 96)
    forecast = make_forecast([0.0] * 24 + [-4.9] * 23 + [-20.0] * 5, "2027-03-26T23:00:00+00:00")
    result = run(make_states(prices=prices), forecast, now=dt.datetime(2027, 3, 26, 13, 30, tzinfo=LOCAL))
    info = info_of(result)
    assert (info["n"], info["b"]) == ("-4.9", "6.00")


def test_next_day_window_on_autumn_dst_day():
    # Planned day Saturday 2027-10-30 (24 h), next day Sunday 2027-10-31 (25 h).
    # The six cold hours are the last six of the 25, so a fixed 24 h window
    # would see only five of them and give a warmer n.
    prices = contiguous_quarters(dt.datetime(2027, 10, 30, tzinfo=LOCAL), 96)
    forecast = make_forecast([0.0] * 24 + [0.0] * 19 + [-4.9] * 6 + [-20.0] * 5, "2027-10-29T22:00:00+00:00")
    result = run(make_states(prices=prices), forecast, now=dt.datetime(2027, 10, 29, 13, 30, tzinfo=LOCAL))
    info = info_of(result)
    assert (info["n"], info["b"]) == ("-4.9", "6.00")


def test_utc_price_datetimes():
    reference = planned(run(make_states(), day(-2.5)))[1]
    utc_prices = [
        {"start": e["start"].astimezone(UTC), "end": e["end"].astimezone(UTC),
         "value": e["value"]}
        for e in fixture_prices()
    ]
    assert planned(run(make_states(prices=utc_prices), day(-2.5)))[1] == reference
    string_prices = [
        {"start": e["start"].isoformat(), "end": e["end"].isoformat(), "value": e["value"]}
        for e in utc_prices
    ]
    assert planned(run(make_states(prices=string_prices), day(-2.5)))[1] == reference


def test_hourly_price_slots():
    first = dt.datetime(2026, 11, 21, tzinfo=LOCAL)
    hourly = [
        {"start": first + dt.timedelta(hours=i), "end": first + dt.timedelta(hours=i + 1),
         "value": 1.0 + i / 10}
        for i in range(24)
    ]
    result = run(make_states(prices=hourly), day(-2.5))
    _, (date, _, info) = planned(result)
    assert date == "2026-11-21"
    # Non-DST values prove the 24 slots were expanded to 96 quarters.
    assert (info["t"], info["b"]) == ("-2.5", "8.00")


def test_dst_day_empty_plan():
    spring = contiguous_quarters(dt.datetime(2027, 3, 28, tzinfo=LOCAL), 92)
    result = run(make_states(prices=spring), day(0.0), now=dt.datetime(2027, 3, 27, 13, 30, tzinfo=LOCAL))
    assert result.exception is None
    assert len(result.service_calls) == 1
    assert result.service_calls[0][2]["value"] == "2027-03-28 |t=na;l=na;k=na;c=na;b=0.00;p=na;e=na"
    autumn = contiguous_quarters(dt.datetime(2027, 10, 31, tzinfo=LOCAL), 100)
    result = run(make_states(prices=autumn), day(0.0), now=dt.datetime(2027, 10, 30, 13, 30, tzinfo=LOCAL))
    assert result.exception is None
    assert len(result.service_calls) == 1
    assert result.service_calls[0][2]["value"] == "2027-10-31 |t=na;l=na;k=na;c=na;b=0.00;p=na;e=na"


def test_dst_day_with_gap_is_an_error():
    spring = contiguous_quarters(dt.datetime(2027, 3, 28, tzinfo=LOCAL), 92)
    gapped = spring[:40] + spring[41:]
    result = run(make_states(prices=gapped), day(0.0), now=dt.datetime(2027, 3, 27, 13, 30, tzinfo=LOCAL))
    assert result.exception is None
    assert result.service_calls == []
    assert result.errors


def test_slot_choice():
    plan = "{} |t=0.0;l=22.00;k=22.00;c=1.00;b=8.00;p=2.00"

    def target(slot_a, slot_b):
        result = run(make_states(slot_a=slot_a, slot_b=slot_b), day(-2.5))
        assert result.exception is None
        return result, (result.service_calls[0][2]["entity_id"] if result.service_calls else None)

    a, b = "input_text.heating_plan_a", "input_text.heating_plan_b"
    assert target("", "")[1] == a
    assert target("unknown", "")[1] == a
    assert target("hello", "")[1] == a
    assert target(plan.format("2026-11-20"), "")[1] == b
    assert target(plan.format("2026-11-19"), plan.format("2026-11-20"))[1] == a
    for slot_a, slot_b in [(plan.format("2026-11-21"), ""), ("", plan.format("2026-11-21"))]:
        result, entity = target(slot_a, slot_b)
        assert entity is None
        assert result.errors == []
        assert result.exception is None


def test_write_is_blocking():
    result = run(make_states(), day(-2.5))
    assert result.exception is None
    assert result.service_calls[0][3] is True


# --- Block optimisation --------------------------------------------------

TOMORROW = dt.datetime(2026, 11, 21, tzinfo=LOCAL)


def day_prices(base, spans=()):
    """Tomorrow's 96 quarter entries at `base`, with (start_h, end_h, value) spans."""
    entries = contiguous_quarters(TOMORROW, 96, base)
    for start, end, value in spans:
        for q in range(int(start * 4), int(end * 4)):
            entries[q]["value"] = value
    return entries


def blocks_of(result):
    return planned(result)[1][1]


def to_quarter(text):
    hours, minutes = text.split(":")
    return int(hours) * 4 + int(minutes) // 15


def block_quarters(block):
    start, end = block.split("-")
    return to_quarter(start), to_quarter(end)


THURSDAY_CASES = [
    ("small limit", {"helpers": {"input_number.heating_block_chilly": "3"}}, day(-2.5),
     ["08:30-11:30"]),
    ("default limit", {}, day(-2.5), ["08:15-16:15"]),
    ("two hours", {"helpers": {"input_number.heating_block_chilly": "2"}}, day(-2.5),
     ["09:30-11:30"]),
    ("large limit", {}, day(7.5), ["07:15-19:15"]),
]


def thursday_plan(label):
    """The parsed plan (date, blocks, info) for one of THURSDAY_CASES."""
    for case_label, kwargs, forecast, _ in THURSDAY_CASES:
        if case_label == label:
            result = run(make_states(**kwargs), forecast)
            assert result.exception is None
            return planned(result)[1]
    raise KeyError(label)


def expected_blocks(label):
    return [case[3] for case in THURSDAY_CASES if case[0] == label][0]


def test_thursday_small_limit():
    assert thursday_plan("small limit")[1] == expected_blocks("small limit")


def test_thursday_default_limit():
    assert thursday_plan("default limit")[1] == expected_blocks("default limit")


def test_thursday_two_hours():
    assert thursday_plan("two hours")[1] == expected_blocks("two hours")


def test_limit_below_the_minimum_block_gives_no_blocks():
    states = make_states(helpers={"input_number.heating_block_chilly": "1.75"})
    _, blocks, info = planned(run(states, day(-2.5)))[1]
    assert info["b"] == "1.75"
    assert blocks == []


def test_thursday_large_limit():
    _, blocks, info = thursday_plan("large limit")
    assert (info["b"], info["p"]) == ("12.00", "2.00")
    assert blocks == expected_blocks("large limit")


@pytest.mark.parametrize("label", [case[0] for case in THURSDAY_CASES])
def test_block_rules(label):
    _, blocks, info = thursday_plan(label)
    assert blocks, "the rules must be checked against a non-empty plan"
    prices = [e["value"] for e in fixture_prices()]
    mean = sum(prices) / len(prices)
    b = round(float(info["b"]) * 4)
    pause = round(float(info["p"]) * 4)
    spans = [block_quarters(block) for block in blocks]
    assert sum(end - start for start, end in spans) <= b
    for index, (start, end) in enumerate(spans):
        length = end - start
        assert 8 <= length <= b
        known = prices[end:min(end + 96, 96)]
        reference = (sum(known) + (96 - len(known)) * mean) / 96
        assert sum(prices[start:end]) / length - reference > 0.10
        if index + 1 < len(spans):
            assert spans[index + 1][0] - end >= pause


def test_flat_day_no_blocks():
    assert blocks_of(run(make_states(prices=day_prices(1.0)), day(-2.5))) == []
    nearly_flat = day_prices(1.0, [(23, 24, 1.05)])
    assert blocks_of(run(make_states(prices=nearly_flat), day(-2.5))) == []


def test_only_the_expensive_part():
    # One expensive hour: the block is the 2 h minimum around it, not the 8 h limit.
    prices = day_prices(0.50, [(0, 2, -0.2), (17, 18, 1.5)])
    assert blocks_of(run(make_states(prices=prices), day(-2.5))) == ["17:00-19:00"]


def test_tie_is_deterministic():
    # Two equal 2 h peaks 12 h apart, and a limit that fits one of them. Their
    # 24 h windows have the same mean: the first sees the second peak, the
    # second sees 12 h more of the day mean (7/6), which weighs the same.
    prices = day_prices(1.0, [(0, 2, 2.0), (12, 14, 2.0)])
    helpers = {"input_number.heating_block_chilly": "2"}
    for _ in range(3):
        result = run(make_states(prices=prices, helpers=helpers), day(-2.5))
        assert blocks_of(result) == ["00:00-02:00"]


MIDNIGHT_PRICES = [(0, 3, 3.0)]
INFO_TAIL = "|t=-2.5;l=22.50;k=22.00;c=1.00;b=8.00;p=2.00"


@pytest.mark.parametrize("today_slot, expected", [
    ("2026-11-20 21:00-24:00" + INFO_TAIL, ["02:00-04:00"]),
    ("2026-11-20 22:30-23:30" + INFO_TAIL, ["01:30-03:30"]),
    ("2026-11-20 08:00-09:00,22:30-23:30" + INFO_TAIL, ["01:30-03:30"]),
    ("2026-11-19 21:00-24:00" + INFO_TAIL, ["00:00-03:00"]),
])
def test_midnight_gap_carried(today_slot, expected):
    states = make_states(prices=day_prices(1.0, MIDNIGHT_PRICES), slot_a=today_slot)
    result = run(states, day(-2.5))
    assert result.exception is None
    assert blocks_of(result) == expected


def test_midnight_gap_carried_from_slot_b():
    states = make_states(prices=day_prices(1.0, MIDNIGHT_PRICES), slot_a="hello",
                         slot_b="2026-11-20 21:00-24:00" + INFO_TAIL)
    entity, (_, blocks, _) = planned(run(states, day(-2.5)))
    assert entity == "input_text.heating_plan_a"
    assert blocks == ["02:00-04:00"]


@pytest.mark.parametrize("today_slot, expected", [
    ("2026-11-20 xx|yy", ["00:00-03:00"]),
    ("2026-11-20 ", ["00:00-03:00"]),
    ("2026-11-20", ["00:00-03:00"]),
    ("2026-11-20 21:00-24:00,|yy", ["02:00-04:00"]),
    ("2026-11-20 21:00-2²:00|yy", ["00:00-03:00"]),
    # The last valid piece is 21:00-24:00; the malformed ones after it are skipped.
    ("2026-11-20 21:00-24:00,25:00-26:00,22:00-21:00,23:10-23:40,ab:cd-ef:gh|yy",
     ["02:00-04:00"]),
])
def test_garbage_slots(today_slot, expected):
    states = make_states(prices=day_prices(1.0, MIDNIGHT_PRICES), slot_a="hello",
                         slot_b=today_slot)
    entity, (_, blocks, _) = planned(run(states, day(-2.5)))
    assert entity == "input_text.heating_plan_a"
    assert blocks == expected


def test_worst_case_runtime():
    helpers = {"input_number.heating_block_warm": "16",
               "input_number.heating_min_pause": "0.25"}
    result = run(make_states(helpers=helpers), day(10.0))
    info = info_of(result)
    assert (info["b"], info["p"]) == ("16.00", "0.25")
    assert result.elapsed < 0.5


def load_day(name):
    with open(FIXTURE.parent / name, encoding="utf8") as fil:
        raw = json.load(fil)
    return [{"start": dt.datetime.fromisoformat(e["start"]),
             "end": dt.datetime.fromisoformat(e["end"]),
             "value": e["value"]} for e in raw]


def test_extra_blocks_must_pay_the_excess():
    """2026-11-27, limit 6.25 h: from the one-block plan 08:00-14:15, two blocks
    gain 0.19 and fall short; three blocks gain 0.29 against it and pass."""
    states = make_states(prices=load_day("prices_2026-11-27.json"), laundry="22.62", kitchen="22.18",
                         helpers={"input_number.heating_min_excess": "0.2"})
    forecast = make_forecast([-4.5] * 24, "2026-11-26T23:00:00+00:00")
    now = dt.datetime(2026, 11, 26, 13, 30, tzinfo=LOCAL)
    tomorrow, blocks, info = planned(run(states, forecast, now))[1]
    assert tomorrow == "2026-11-27"
    assert (info["b"], info["p"]) == ("6.25", "2.00")
    assert blocks == ["08:00-10:15", "12:15-14:15", "16:15-18:15"]


def test_evening_plateau_is_blocked():
    """2026-11-22: the evening plateau is blocked, not the cheaper hours after it.

    Valued against the 1.5 h gap after each block the plan was
    01:00-04:00,20:45-23:45: it let the heat pump run through the 1.4-1.57 kr
    plateau and blocked at 1.29 kr once the price fell. With a separate 4 h
    max block it was 15:30-17:30,18:30-22:30, a pause at the peak.
    """
    with open(FIXTURE.parent / "prices_2026-11-22.json", encoding="utf8") as fil:
        raw = json.load(fil)
    prices = [{"start": dt.datetime.fromisoformat(e["start"]),
               "end": dt.datetime.fromisoformat(e["end"]),
               "value": e["value"]} for e in raw]
    states = make_states(prices=prices, laundry="22.81", kitchen="22.00")
    forecast = make_forecast([-1.7] * 24, "2026-11-21T23:00:00+00:00")
    now = dt.datetime(2026, 11, 21, 13, 30, tzinfo=LOCAL)
    tomorrow, blocks, info = planned(run(states, forecast, now))[1]
    assert tomorrow == "2026-11-22"
    assert (info["b"], info["p"]) == ("8.25", "2.00")
    assert blocks == ["14:30-22:45"]


def test_both_peaks_when_the_limit_has_room():
    """2026-12-16: a morning and an evening peak, limit 9.5 h.

    Valued against the 24 h after it, the morning block saw the evening peak as
    time to buy the heat back and missed the excess by 0.01 (plan 15:30-19:30).
    """
    states = make_states(prices=load_day("prices_2026-12-16.json"), laundry="23.71", kitchen="22.96",
                         helpers={"input_number.heating_min_excess": "0.2"})
    forecast = make_forecast([1.7] * 48, "2026-12-15T23:00:00+00:00")
    now = dt.datetime(2026, 12, 15, 13, 30, tzinfo=LOCAL)
    result = run(states, forecast, now)
    tomorrow, blocks, info = planned(result)[1]
    assert tomorrow == "2026-12-16"
    assert (info["b"], info["p"]) == ("9.50", "2.00")
    assert blocks == ["08:15-10:45", "15:30-19:45"]
    # The morning block passes against a reference that skips the evening block.
    assert result.warnings == []


def test_extra_block_that_misses_the_excess_is_not_taken():
    """2026-12-16 with a 5 h limit: the morning block would only gain 0.19 per
    new quarter over the evening block alone, so the plan stays at one block."""
    anchors = {"input_number.heating_block_" + name: "5" for name in ("cold", "chilly", "mild", "warm")}
    anchors["input_number.heating_min_excess"] = "0.2"
    states = make_states(prices=load_day("prices_2026-12-16.json"), laundry="23.71", kitchen="22.96",
                         helpers=anchors)
    forecast = make_forecast([1.7] * 48, "2026-12-15T23:00:00+00:00")
    now = dt.datetime(2026, 12, 15, 13, 30, tzinfo=LOCAL)
    tomorrow, blocks, info = planned(run(states, forecast, now))[1]
    assert tomorrow == "2026-12-16"
    assert info["b"] == "5.00"
    assert blocks == ["15:30-19:30"]


def test_split_without_new_quarters():
    # Two peaks 2 h apart and room for one 10 h block over both: the split
    # blocks no new quarter and is taken because the plan's value rises.
    prices = day_prices(1.0, [(6, 10, 3.0), (12, 16, 3.0)])
    helpers = {"input_number.heating_min_excess": "0.2"}
    assert blocks_of(run(make_states(prices=prices, helpers=helpers), day(2.5))) == ["06:00-10:00", "12:00-16:00"]


def test_block_below_the_excess_is_logged():
    # The evening block (1.53) pays through the bonus it gives the 8 h block
    # before it, but clears only 0.18 on its own.
    prices = day_prices(1.0, [(6, 14, 2.0), (20, 22, 1.53)])
    states = make_states(prices=prices, helpers={"input_number.heating_min_excess": "0.2"})
    result = run(states, day(2.5))
    assert blocks_of(result) == ["06:00-14:00", "20:00-22:00"]
    assert result.warnings == ["heating_plan: block 20:00-22:00 clears 0.18 over its reference, below 0.20"]
