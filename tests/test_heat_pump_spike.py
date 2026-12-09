"""Tests for the read-only heat pump weather-delta spike (issue #5)."""
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.heat_pump_spike.model import (  # noqa: E402
    COMPRESSOR, KITCHEN, LAUNDRY, LIVING, OUTDOOR, PRICE, TZ, Day,
    add_deltas, bootstrap, build_days, design, fit, outage_fraction, report,
    switch_on_fractions,
)


def ms(local):
    """Local `YYYY-MM-DD HH:MM` to UTC epoch milliseconds."""
    return int(datetime.strptime(local, "%Y-%m-%d %H:%M").replace(tzinfo=TZ).timestamp() * 1000)


def row(local, **vals):
    return dict(start=ms(local), **vals)


def day_rows(day, hours=range(24), **vals):
    return [row(f"{day} {h:02d}:00", **vals) for h in hours]


def full_day(day, out=0.0, room=22.0):
    """Minimal valid day: outdoor, compressor (running), price, laundry, kitchen."""
    return {
        OUTDOOR: day_rows(day, mean=out),
        COMPRESSOR: day_rows(day, min=900.0, max=1200.0),
        PRICE: day_rows(day, state=1.0),
        LAUNDRY: day_rows(day, mean=room),
        KITCHEN: day_rows(day, mean=room),
    }


def test_outage_fraction_rules():
    assert outage_fraction(10, 20, True) == 1.0
    assert outage_fraction(10, 900, True) == 0.5
    assert outage_fraction(10, 20, False) == 0.0
    assert outage_fraction(10, 20, None) == 0.0
    assert outage_fraction(900, 1200, True) == 0.0
    assert outage_fraction(None, None, True) == 0.0


def test_utc_hour_goes_to_local_day():
    utc_2300 = int(datetime(2025, 11, 30, 23, 0, tzinfo=timezone.utc).timestamp() * 1000)
    days = build_days({OUTDOOR: [{"start": utc_2300, "mean": 1.0}]}, {})
    assert [d.date for d in days] == [date(2025, 12, 1)]


def test_dst_day_is_valid():
    # 2026-03-29: 02:00 local does not exist, so the day has 23 hours.
    hours = [h for h in range(24) if h != 2]
    temps = [float(h) for h in hours]
    stats = {
        OUTDOOR: [row(f"2026-03-29 {h:02d}:00", mean=t) for h, t in zip(hours, temps)],
        COMPRESSOR: day_rows("2026-03-29", hours, min=900.0, max=1200.0),
        PRICE: day_rows("2026-03-29", hours, state=1.0),
        LAUNDRY: day_rows("2026-03-29", hours, mean=22.0),
        KITCHEN: day_rows("2026-03-29", hours, mean=22.0),
    }
    (d,) = build_days(stats, {})
    assert d.valid is True
    assert abs(d.out - sum(temps) / len(temps)) < 1e-9


def test_short_price_day_before_switch_is_invalid():
    # Price statistics for 2025-10-30..2026-01-11 cover only 00-13; the rule
    # cannot classify the afternoon, so such a day must not be regressed.
    stats = full_day("2025-11-10")
    stats[PRICE] = day_rows("2025-11-10", range(14), state=1.0)
    (d,) = build_days(stats, {})
    assert d.valid is False


def test_missing_price_after_switch_start_is_valid():
    stats = full_day("2026-11-21")
    del stats[PRICE]
    (d,) = build_days(stats, {})
    assert d.valid is True


def test_first_switch_day_uses_rule():
    # Switch history begins at 19:30 on 2026-10-20, so that day uses the rule.
    stats = full_day("2026-10-20")
    stats[PRICE] = [row(f"2026-10-20 {h:02d}:00", state=float(h + 1)) for h in range(24)]
    stats[COMPRESSOR] = [
        row(f"2026-10-20 {h:02d}:00", min=5.0, max=20.0) if 14 <= h < 19
        else row(f"2026-10-20 {h:02d}:00", min=900.0, max=1200.0)
        for h in range(24)
    ]
    (d,) = build_days(stats, {})
    assert d.outage_h == 5.0


def test_row_without_values_is_skipped():
    stats = full_day("2025-11-10")
    stats[OUTDOOR] = [row(f"2025-11-10 {h:02d}:00", mean=float(h)) for h in range(24)]
    del stats[OUTDOOR][5]["mean"]
    (d,) = build_days(stats, {})
    expected = [float(h) for h in range(24) if h != 5]
    assert abs(d.out - sum(expected) / 23) < 1e-9


def test_outage_hours_sum():
    stats = full_day("2025-11-10")
    stats[PRICE] = [row(f"2025-11-10 {h:02d}:00", state=float(h + 1)) for h in range(24)]
    off = {1, 2, 3, 20, 21, 22}
    stats[COMPRESSOR] = [
        row(f"2025-11-10 {h:02d}:00", min=5.0, max=20.0) if h in off
        else row(f"2025-11-10 {h:02d}:00", min=900.0, max=1200.0)
        for h in range(24)
    ]
    (d,) = build_days(stats, {})
    assert d.outage_h == 3.0


def test_switch_fractions():
    changes = [
        (datetime(2026, 11, 21, 0, 0, tzinfo=TZ), "off"),
        (datetime(2026, 11, 21, 7, 15, tzinfo=TZ), "on"),
        (datetime(2026, 11, 21, 9, 30, tzinfo=TZ), "off"),
    ]
    frac = switch_on_fractions(changes)
    assert frac[datetime(2026, 11, 21, 7, 0, tzinfo=TZ)] == 0.75
    assert frac[datetime(2026, 11, 21, 8, 0, tzinfo=TZ)] == 1.0
    assert frac[datetime(2026, 11, 21, 9, 0, tzinfo=TZ)] == 0.5
    stats = full_day("2026-11-21")
    # Compressor rows say "off" all day; the switch history must win.
    stats[COMPRESSOR] = day_rows("2026-11-21", min=5.0, max=20.0)
    stats[PRICE] = day_rows("2026-11-21", state=5.0)
    (d,) = build_days(stats, frac)
    assert d.outage_h == 2.25


def test_stove_flag():
    def living(rise_hours):
        vals = {h: 22.0 for h in range(24)}
        vals[rise_hours[0]] = 22.3
        vals[rise_hours[1]] = 22.6
        return [row(f"2025-11-10 {h:02d}:00", mean=v, max=v) for h, v in vals.items()]

    stats = full_day("2025-11-10")
    stats[LIVING] = living((21, 22))
    assert build_days(stats, {})[0].stove is True
    stats[LIVING] = living((10, 11))
    assert build_days(stats, {})[0].stove is False


def test_deltas():
    stats = {k: [] for k in (OUTDOOR, COMPRESSOR, PRICE, LAUNDRY, KITCHEN)}
    for i, out in enumerate([-3.0, -3.0, -3.0, 3.0, 5.0]):
        for k, v in full_day(f"2025-11-{10 + i:02d}", out=out).items():
            stats[k] += v
    days = build_days(stats, {})
    add_deltas(days)
    assert days[3].back_delta == 6.0
    assert days[3].fwd_delta == 2.0
    assert days[0].back_delta is None
    assert days[4].fwd_delta is None


# --- Task 2: regression, bootstrap and report -------------------------------

def synthetic_days(start, n, seed=0, effect=-0.12, interaction=0.01, invalid=()):
    """Consecutive days whose rooms follow a known next-day block effect."""
    rnd = random.Random(seed)
    days = [
        Day(
            date=start + timedelta(days=i),
            valid=i not in invalid,
            out=rnd.uniform(-8.0, 7.0),
            outage_h=rnd.uniform(0.0, 10.0),
            pv_kwh=0.0,
        )
        for i in range(n)
    ]
    add_deltas(days)
    for i, d in enumerate(days):
        prev = days[i - 1] if i > 0 else None
        base = 22.0
        if prev is not None and prev.back_delta is not None:
            base += effect * prev.outage_h + interaction * prev.outage_h * prev.back_delta
        noise = rnd.gauss(0.0, 0.02)
        d.rooms = {"laundry": base + noise, "kitchen": base + noise, "living": base + noise}
    return days


def test_design_recovers_known_effect():
    days = synthetic_days(date(2025, 11, 1), 200)
    X, y, names, weeks, dates = design(days, "kitchen", False, True)
    coef = fit(X, y)
    assert abs(coef[names.index("outage_1")] - (-0.12)) < 0.005
    assert abs(coef[names.index("outage_1_x_back")] - 0.01) < 0.005


def test_excluded_days_drop_rows():
    days = synthetic_days(date(2026, 11, 20), 21)
    laundry_dates = design(days, "laundry", False, True)[4]
    kitchen_dates = design(days, "kitchen", False, True)[4]
    assert date(2026, 12, 2) not in laundry_dates
    assert date(2026, 12, 2) in kitchen_dates
    assert date(2026, 11, 29) not in laundry_dates
    assert date(2026, 11, 29) not in kitchen_dates


def test_row_needs_full_window():
    days = synthetic_days(date(2025, 11, 1), 15, invalid={5})
    dates = design(days, "kitchen", False, True)[4]
    assert dates == [date(2025, 11, 1) + timedelta(days=i) for i in (10, 11, 12, 13)]


def test_row_without_deltas_is_dropped():
    days = synthetic_days(date(2025, 11, 1), 15)
    for d in days:
        d.back_delta = None
    assert design(days, "kitchen", False, True)[4] == []


def test_bootstrap_rank_deficient_is_finite():
    rnd = np.random.default_rng(0)
    n = 70
    weeks = [(2025, 45 + i // 7) for i in range(n)]
    sparse = np.array([1.0 if w == (2025, 45) else 0.0 for w in weeks])
    X = np.column_stack([np.ones(n), rnd.normal(size=n), sparse])
    y = rnd.normal(size=n)
    draws = bootstrap(X, y, weeks, draws=50)
    assert draws.shape == (50, 3)
    assert np.isfinite(draws).all()


def test_report_lists_sections():
    days = synthetic_days(date(2025, 11, 1), 120)
    days[30].stove = True
    text = report(days, draws=20)
    for needle in ("## laundry", "## kitchen", "outage_1_x_back", "Actionable (", "Stove days detected", "2025-12-01"):
        assert needle in text


def test_report_names_the_deciding_run():
    days = synthetic_days(date(2025, 11, 1), 60)
    text = report(days, draws=5)
    assert "Actionable (stove-filtered):" in text
    assert "Actionable (all days):" in text


def test_report_lists_only_heating_season_stove_days():
    days = synthetic_days(date(2025, 11, 1), 60)
    days[10].stove = True
    days[20].stove = True
    days[20].out = 15.0  # A warm evening: evening sun, not the stove.
    text = report(days, draws=5)
    assert str(days[10].date) in text
    assert str(days[20].date) not in text.split("Stove days detected")[1]


def test_report_forecast_horizon():
    days = synthetic_days(date(2025, 11, 1), 60)
    horizon = {
        "fetched_at": "2026-12-07T13:12:00+01:00",
        "hourly": {"first": "2026-12-07T13:00:00+01:00", "last": "2026-12-09T03:00:00+01:00"},
        "daily": {"first": "2026-12-07T12:00:00+01:00", "last": "2026-12-16T12:00:00+01:00"},
    }
    text = report(days, horizon=horizon, draws=5)
    assert "hourly forecast covers D+2: no" in text
    assert "daily forecast covers D+2: yes" in text


def test_report_horizon_is_lead_time_from_1312():
    # Fetched late in the evening: what counts is the lead time a 13:12 run
    # would get (58.8 h to the end of D+2), not the fetch date.
    days = synthetic_days(date(2025, 11, 1), 60)
    horizon = {
        "fetched_at": "2026-12-07T21:33:00+01:00",
        "hourly": {"first": "2026-12-07T21:00:00+01:00", "last": "2026-12-09T23:00:00+01:00"},
        "daily": {"first": "2026-12-07T21:00:00+01:00", "last": "2026-12-16T12:00:00+01:00"},
    }
    text = report(days, horizon=horizon, draws=5)
    assert "hourly forecast covers D+2: no" in text
    assert "50.5 h" in text
