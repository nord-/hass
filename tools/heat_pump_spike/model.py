"""Pure functions for the heat pump weather-delta spike (issue #5).

Input is Home Assistant's hourly long-term statistics, as fetched by
`fetch.py`: statistic id -> list of rows {"start": epoch ms, "mean"?,
"min"?, "max"?, "state"?}. Nothing here does I/O.
"""
from dataclasses import dataclass, field
from datetime import date as Date, datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np

TZ = ZoneInfo("Europe/Stockholm")

OUTDOOR = "sensor.template_home_temp"
LAUNDRY = "sensor.felix_rum_temperature"
KITCHEN = "sensor.xiaomi_lys3_temperatur"
LIVING = "sensor.vardagsrummet_temperature"
COMPRESSOR = "sensor.shelly_3em_c45bbe55c55e_power_2"
PV = "sensor.template_fronius_solar_power"
PRICE = "sensor.nordpool_kwh_se3_sek_3_095_0"
ROOMS = {"laundry": LAUNDRY, "kitchen": KITCHEN, "living": LIVING}

# Switch history (`switch.varmepumpen_a`, on = blocked) begins at 19:30 on
# 2026-10-20; from the first full day on it is the ground truth for outage.
SWITCH_START = datetime(2026, 10, 21, tzinfo=TZ)

OFF_WATTS = 30.0
MIN_HOURS = 22
STOVE_RISE = 0.5
STOVE_FIRST_HOUR = 16


@dataclass
class Day:
    date: Date
    valid: bool
    out: float | None
    outage_h: float
    pv_kwh: float
    rooms: dict = field(default_factory=dict)
    stove: bool = False
    back_delta: float | None = None
    fwd_delta: float | None = None


def outage_fraction(p_min, p_max, upper_half):
    """The reviewer's rule for one hour before the switch history starts.

    Natural idling also shows as a compressor below OFF_WATTS, so only an
    hour in the upper half of its day's prices counts as blocked.
    """
    if p_min is None or p_max is None or not upper_half:
        return 0.0
    if p_max < OFF_WATTS:
        return 1.0
    if p_min < OFF_WATTS:
        return 0.5
    return 0.0


def _hour(start_ms):
    return datetime.fromtimestamp(start_ms / 1000.0, TZ)


def switch_on_fractions(changes, end=None):
    """Local hour start -> fraction of the hour the switch was `on`.

    `changes` is a sorted list of (aware datetime, state). The last state
    runs until `end`; without `end` it is dropped, since its length is unknown.
    """
    fractions = {}
    bounds = list(changes) + ([(end, None)] if end is not None else [])
    for (start, state), (stop, _) in zip(bounds, bounds[1:]):
        if state != "on":
            continue
        t = start.timestamp()
        stop_ts = stop.timestamp()
        while t < stop_ts:
            hour_ts = t - (t % 3600)
            step_end = min(hour_ts + 3600, stop_ts)
            key = datetime.fromtimestamp(hour_ts, TZ)
            fractions[key] = fractions.get(key, 0.0) + (step_end - t) / 3600.0
            t = step_end
    return fractions


def _by_day(rows, *keys):
    """Local date -> list of (hour, row) for rows that carry every key."""
    out = {}
    for r in rows:
        if all(r.get(k) is not None for k in keys):
            h = _hour(r["start"])
            out.setdefault(h.date(), []).append((h, r))
    return out


def _mean(values):
    return sum(values) / len(values) if values else None


def _is_stove(living_hours):
    """Living room hourly mean rising STOVE_RISE within 2 h, in the evening."""
    by_hour = {h.hour: r["mean"] for h, r in living_hours}
    for hour in range(max(STOVE_FIRST_HOUR, 2), 24):
        if hour in by_hour and hour - 2 in by_hour and by_hour[hour] - by_hour[hour - 2] >= STOVE_RISE:
            return True
    return False


def _outage_hours(compressor_hours, price_hours, switch):
    prices = {h: r["state"] for h, r in price_hours}
    known = list(prices.values())
    mid = median(known) if known else None
    total = 0.0
    hours = {h for h, _ in compressor_hours}
    for h, r in compressor_hours:
        if h >= SWITCH_START:
            continue
        price = prices.get(h)
        upper = None if price is None or mid is None else price > mid
        total += outage_fraction(r.get("min"), r.get("max"), upper)
    for h, frac in switch.items():
        if h >= SWITCH_START and h in hours:
            total += frac
    return total


def build_days(stats, switch):
    """Hourly statistics -> one Day per local date that has outdoor data."""
    outdoor = _by_day(stats.get(OUTDOOR, []), "mean")
    compressor = _by_day(stats.get(COMPRESSOR, []), "min", "max")
    prices = _by_day(stats.get(PRICE, []), "state")
    pv = _by_day(stats.get(PV, []), "mean")
    rooms = {k: _by_day(stats.get(e, []), "mean") for k, e in ROOMS.items()}

    switch_by_day = {}
    for h, frac in switch.items():
        switch_by_day.setdefault(h.date(), {})[h] = frac

    days = []
    for d in sorted(outdoor):
        comp = compressor.get(d, [])
        required = [outdoor, compressor, rooms["laundry"], rooms["kitchen"]]
        if datetime.combine(d, datetime.min.time(), TZ) < SWITCH_START:
            # The rule needs the whole day's prices to find its upper half.
            required.append(prices)
        valid = all(len(series.get(d, [])) >= MIN_HOURS for series in required)
        days.append(Day(
            date=d,
            valid=valid,
            out=_mean([r["mean"] for _, r in outdoor[d]]),
            outage_h=_outage_hours(comp, prices.get(d, []), switch_by_day.get(d, {})),
            pv_kwh=sum(r["mean"] for _, r in pv.get(d, [])) / 1000.0,
            rooms={k: _mean([r["mean"] for _, r in series.get(d, [])]) for k, series in rooms.items()},
            stove=_is_stove(rooms["living"].get(d, [])),
        ))
    return days


def add_deltas(days):
    """Set back_delta and fwd_delta where all neighbours are consecutive and valid."""
    by_date = {d.date: d for d in days}

    def out_of(day, offset):
        other = by_date.get(day.date + timedelta(days=offset))
        return other.out if other is not None and other.valid else None

    for d in days:
        if not d.valid:
            continue
        before = [out_of(d, -i) for i in (1, 2, 3)]
        if all(v is not None for v in before):
            d.back_delta = d.out - sum(before) / 3.0
        after = out_of(d, 1)
        if after is not None:
            d.fwd_delta = after - d.out


# --- Regression ---------------------------------------------------------------

MAX_OUT = 8.0
SUBSET_PREV_OUT = 4.0
ACTION_DELTA = 5.0
ACTION_EFFECT = 0.03
PRIMARY_ROOMS = ("laundry", "kitchen")
INTERACTIONS = ("outage_1_x_back", "outage_1_x_fwd", "outage_0_x_back", "outage_0_x_fwd")
BASE_TERMS = ("outage_0", "outage_1", "outage_2", "outage_3", "placebo_outage_next")

# Wood stove and the tin can, from the issue's list of disturbed days. The
# weather shift of 29/11-1/12 is the signal here, so it is not excluded.
_ALL_ROOMS_EXCLUDED = {Date(2026, 11, 28), Date(2026, 11, 29), Date(2026, 11, 30),
                       Date(2026, 12, 3), Date(2026, 12, 4)}
EXCLUDED = {
    "laundry": _ALL_ROOMS_EXCLUDED | {Date(2026, 12, 2)},
    "kitchen": set(_ALL_ROOMS_EXCLUDED),
    "living": set(_ALL_ROOMS_EXCLUDED),
}


def _window(by_date, d):
    """Days d-4..d+1, or None when any is missing or invalid."""
    window = [by_date.get(d.date + timedelta(days=k)) for k in range(-4, 2)]
    if any(w is None or not w.valid for w in window):
        return None
    return window


def design(days, room, filter_stove, interactions, max_prev_out=None):
    """Design matrix for room r: (X, y, names, ISO weeks, dates)."""
    by_date = {d.date: d for d in days}
    rows, ys, weeks, dates, months = [], [], [], [], []
    for d in days:
        if not d.valid or d.out is None or d.out >= MAX_OUT:
            continue
        if d.date in EXCLUDED.get(room, set()) or d.rooms.get(room) is None:
            continue
        window = _window(by_date, d)
        if window is None:
            continue
        d4, d3, d2, d1, d0, dn = window
        if filter_stove and (d0.stove or d1.stove):
            continue
        if max_prev_out is not None and not d1.out < max_prev_out:
            continue
        deltas = (d1.back_delta, d1.fwd_delta, d0.back_delta, d0.fwd_delta)
        if interactions and any(v is None for v in deltas):
            continue
        row = {
            "outage_0": d0.outage_h, "outage_1": d1.outage_h,
            "outage_2": d2.outage_h, "outage_3": d3.outage_h,
            "out_0": d0.out, "out_1": d1.out, "out_23": (d2.out + d3.out) / 2.0,
            "pv_0": d0.pv_kwh, "pv_1": d1.pv_kwh,
            "placebo_outage_next": dn.outage_h,
        }
        if interactions:
            row["outage_1_x_back"] = d1.outage_h * d1.back_delta
            row["outage_1_x_fwd"] = d1.outage_h * d1.fwd_delta
            row["outage_0_x_back"] = d0.outage_h * d0.back_delta
            row["outage_0_x_fwd"] = d0.outage_h * d0.fwd_delta
        rows.append(row)
        ys.append(d0.rooms[room])
        iso = d0.date.isocalendar()
        weeks.append((iso[0], iso[1]))
        dates.append(d0.date)
        months.append(d0.date.strftime("%Y-%m"))

    month_names = [f"month:{m}" for m in sorted(set(months))[1:]]
    term_names = list(rows[0]) if rows else []
    names = ["const"] + month_names + term_names
    X = np.array([
        [1.0] + [1.0 if f"month:{m}" == mn else 0.0 for mn in month_names] + [r[t] for t in term_names]
        for r, m in zip(rows, months)
    ]).reshape(len(rows), len(names))
    return X, np.array(ys), names, weeks, dates


def fit(X, y):
    return np.linalg.lstsq(X, y, rcond=None)[0]


def bootstrap(X, y, weeks, draws=2000, seed=1):
    """Coefficients from resampling whole ISO weeks with replacement."""
    rng = np.random.default_rng(seed)
    groups = {}
    for i, w in enumerate(weeks):
        groups.setdefault(w, []).append(i)
    keys = list(groups)
    out = np.empty((draws, X.shape[1]))
    for k in range(draws):
        picked = rng.integers(0, len(keys), size=len(keys))
        idx = [i for p in picked for i in groups[keys[p]]]
        out[k] = fit(X[idx], y[idx])
    return out


# --- Report -------------------------------------------------------------------

_RUNS = (
    ("all days", False, None),
    ("stove-filtered", True, None),
    (f"stove-filtered, previous day below {SUBSET_PREV_OUT:+.0f} °C", True, SUBSET_PREV_OUT),
)


def _estimate(days, room, filter_stove, interactions, max_prev_out, draws):
    """name -> (coefficient, 5 %, 95 %), plus the number of rows."""
    X, y, names, weeks, _ = design(days, room, filter_stove, interactions, max_prev_out)
    if len(y) <= X.shape[1]:
        return {}, len(y)
    coef = fit(X, y)
    boot = bootstrap(X, y, weeks, draws=draws)
    lo, hi = np.percentile(boot, [5, 95], axis=0)
    return {n: (coef[i], lo[i], hi[i]) for i, n in enumerate(names)}, len(y)


def _coverage(days, room, filter_stove, max_prev_out):
    """Rows with a block of 4 h or more the day before a shift of 3 °C or more."""
    by_date = {d.date: d for d in days}
    _, _, _, _, dates = design(days, room, filter_stove, True, max_prev_out)
    counts = {"back <= -3": 0, "back >= +3": 0, "fwd <= -3": 0, "fwd >= +3": 0}
    for dt in dates:
        prev = by_date[dt - timedelta(days=1)]
        if prev.outage_h < 4:
            continue
        counts["back <= -3"] += prev.back_delta <= -3
        counts["back >= +3"] += prev.back_delta >= 3
        counts["fwd <= -3"] += prev.fwd_delta <= -3
        counts["fwd >= +3"] += prev.fwd_delta >= 3
    return counts


def _row(name, est):
    if name not in est:
        return f"| {name} | – | – |"
    c, lo, hi = est[name]
    return f"| {name} | {c:+.3f} | {lo:+.3f} to {hi:+.3f} |"


def _passes(est, name):
    if name not in est:
        return False
    c, lo, hi = est[name]
    return (lo > 0 or hi < 0) and abs(c) * ACTION_DELTA >= ACTION_EFFECT


# The plan for D+1 is written at 13:12 on D; its forward delta needs all of
# D+2, which ends 58.8 h later.
NEEDED_LEAD_H = 10.8 + 48.0


def _horizon_lines(horizon):
    fetched = datetime.fromisoformat(horizon["fetched_at"]).astimezone(TZ)
    lines = ["## Forecast horizon", "",
             f"A plan written at 13:12 needs {NEEDED_LEAD_H:.1f} h of forecast to cover D+2. Lead times below are from the fetch at {fetched:%Y-%m-%d %H:%M}.", ""]
    for kind, step in (("hourly", timedelta(hours=1)), ("daily", None)):
        last = datetime.fromisoformat(horizon[kind]["last"]).astimezone(TZ)
        end = last + step if step else datetime.combine(last.date() + timedelta(days=1), datetime.min.time(), TZ)
        lead = (end - fetched).total_seconds() / 3600.0
        lines.append(f"- {kind} forecast ends {last:%Y-%m-%d %H:%M} ({lead:.1f} h ahead); {kind} forecast covers D+2: {'yes' if lead >= NEEDED_LEAD_H else 'no'}")
    lines += ["", "Deltas below are measured outdoor temperatures, not forecasts.", ""]
    return lines


def report(days, horizon=None, draws=2000):
    """Markdown report: the gate, the interaction terms and the verdict."""
    lines = ["# Heat pump weather-delta spike", ""]
    valid = [d for d in days if d.valid]
    if valid:
        lines.append(f"Valid days: {len(valid)} ({valid[0].date} to {valid[-1].date}).")
        lines.append("")
    if horizon:
        lines += _horizon_lines(horizon)

    verdict = {}
    for room in ROOMS:
        lines += [f"## {room}", ""]
        for label, filter_stove, max_prev in _RUNS:
            base, n_base = _estimate(days, room, filter_stove, False, max_prev, draws)
            full, n_full = _estimate(days, room, filter_stove, True, max_prev, draws)
            verdict[(room, label)] = full
            lines += [f"### {label}", "", f"Rows: {n_base} (base model), {n_full} (with interactions).", "",
                      "| Term | Coefficient | 90 % interval |", "|---|---|---|"]
            lines += [_row(t, base) for t in BASE_TERMS]
            lines += [_row(t, full) for t in INTERACTIONS]
            counts = _coverage(days, room, filter_stove, max_prev)
            lines += ["", "Coverage (block of 4 h or more the day before): "
                      + ", ".join(f"{k}: {v}" for k, v in counts.items()), ""]

    def passing(run, terms=INTERACTIONS):
        return [t for t in terms if all(_passes(verdict[(r, run)], t) for r in PRIMARY_ROOMS)]

    def names(terms):
        return ", ".join(terms) if terms else "none"

    every, main, subset = (run[0] for run in _RUNS)
    actionable = passing(main)
    lines += ["## Verdict", "",
              f"Rule: in both laundry and kitchen, the 90 % interval excludes 0 and |coefficient| × {ACTION_DELTA:.0f} °C ≥ {ACTION_EFFECT} °C per blocked hour. The stove-filtered run decides; the all-days run is shown for comparison.", "",
              f"Actionable (stove-filtered): {names(actionable)}",
              f"Actionable (all days): {names(passing(every))}",
              f"Credible (also holds in the {subset} subset): {names(passing(subset, actionable))}", "",
              f"Stove days detected (outdoor mean below {MAX_OUT:.0f} °C): "
              + (", ".join(str(d.date) for d in days if d.stove and d.out is not None and d.out < MAX_OUT) or "none"), ""]
    return "\n".join(lines)

