"""Tests for the templates in packages/chargenode_telemetry.yaml, rendered in jinja2's immutable sandbox."""
import ast
from datetime import datetime, timedelta, timezone

import jinja2.sandbox
import pytest

from test_templates import load_yaml

UTC = timezone.utc
T0 = datetime(2026, 12, 4, 9, 0, 0, tzinfo=UTC)


class FakeState:
    """Stand-in for a Home Assistant State object."""

    def __init__(self, state, attributes=None, last_updated=None, last_changed=None):
        self.state = state
        self.attributes = attributes or {}
        self.last_updated = last_updated or T0
        self.last_changed = last_changed or self.last_updated


class _States:
    """Stub for both `states(eid)` and `states[eid]`."""

    def __init__(self, states):
        self._states = states

    def __call__(self, entity_id):
        found = self._states.get(entity_id)
        return found.state if found else "unknown"

    def __getitem__(self, entity_id):
        return self._states.get(entity_id)


def _float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        if default is None:
            raise
        return default


def _as_datetime(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


def _snapshots_template(automation_id):
    package = load_yaml("packages/chargenode_telemetry.yaml")
    for automation in package["automation"]:
        if automation["id"] == automation_id:
            return automation["actions"][0]["variables"]["snapshots"]
    raise AssertionError(f"automation {automation_id} not found")


def _condition_template(automation_id):
    package = load_yaml("packages/chargenode_telemetry.yaml")
    for automation in package["automation"]:
        if automation["id"] == automation_id:
            return automation["conditions"][0]["value_template"]
    raise AssertionError(f"automation {automation_id} not found")


def _environment():
    # Home Assistant renders in the immutable sandbox, where list.append and dict.update raise.
    env = jinja2.sandbox.ImmutableSandboxedEnvironment()
    env.filters["float"] = _float
    env.filters["as_datetime"] = _as_datetime
    return env


def trigger_starts_run(automation_id, from_state, to_state):
    trigger = {"from_state": from_state, "to_state": to_state}
    template = _environment().from_string(_condition_template(automation_id))
    return template.render(trigger=trigger).strip() == "True"


def render_snapshots(automation_id, states, this=None, trigger=None):
    env = _environment()
    env.filters["as_datetime"] = _as_datetime
    env.globals.update(
        states=_States(states),
        state_attr=lambda eid, attr: (states[eid].attributes.get(attr) if eid in states else None),
        this=this,
        trigger=trigger if trigger is not None else {"platform": "state"},
    )
    output = env.from_string(_snapshots_template(automation_id)).render().strip()
    return ast.literal_eval(output)


# ------------------------------------------------------- trigger condition

AUTOMATIONS = ["chargenode_telemetry_eazy", "chargenode_telemetry_delphine"]


@pytest.mark.parametrize("automation_id", AUTOMATIONS)
def test_a_normal_change_starts_a_run(automation_id):
    assert trigger_starts_run(automation_id, FakeState("55"), FakeState("56"))


@pytest.mark.parametrize("automation_id", AUTOMATIONS)
@pytest.mark.parametrize(
    "from_state, to_state",
    [
        (None, FakeState("56")),
        (FakeState("55"), None),
        (FakeState("unknown"), FakeState("56")),
        (FakeState("unavailable"), FakeState("56")),
        (FakeState(""), FakeState("56")),
        (FakeState("55"), FakeState("unknown")),
        (FakeState("55"), FakeState("unavailable")),
        (FakeState("55"), FakeState("")),
    ],
)
def test_a_missing_or_unusable_state_starts_no_run(automation_id, from_state, to_state):
    assert not trigger_starts_run(automation_id, from_state, to_state)


# ---------------------------------------------------------------- Eazy

EAZY = "chargenode_telemetry_eazy"


def eazy_states(**overrides):
    states = {
        "sensor.tesla_battery_level": FakeState("55"),
        "sensor.tesla_charge_limit_soc": FakeState("80"),
        "sensor.tesla_state": FakeState("online"),
        "binary_sensor.tesla_plugged_in": FakeState("off"),
        "sensor.tesla_charger_power": FakeState("0"),
        "sensor.tesla_time_to_full_charge": FakeState("0"),
        "sensor.tesla_est_battery_range": FakeState("310.5"),
        "sensor.tesla_odometer": FakeState("12345.6"),
        "device_tracker.tesla_location": FakeState(
            "home", {"latitude": 59.3, "longitude": 18.0}
        ),
    }
    states.update(overrides)
    return states


def eazy(**overrides):
    return render_snapshots(EAZY, eazy_states(**overrides))


def test_eazy_baseline_has_all_nine_fields():
    assert eazy() == [
        {
            "measuredAt": "2026-12-04T09:00:00Z",
            "stateOfChargePercent": 55.0,
            "chargeLimitPercent": 80.0,
            "isCharging": False,
            "isPluggedIn": False,
            "chargingPowerKw": 0.0,
            "timeToCompleteChargeMinutes": 0,
            "estimatedRangeKm": 310.5,
            "odometerKm": 12345.6,
            "position": {"latitude": 59.3, "longitude": 18.0},
        }
    ]


def test_eazy_time_to_full_is_whole_minutes():
    snap = eazy(**{"sensor.tesla_time_to_full_charge": FakeState("1.25")})[0]
    assert snap["timeToCompleteChargeMinutes"] == 75
    assert isinstance(snap["timeToCompleteChargeMinutes"], int)


def test_eazy_measured_at_is_newest_included_last_updated():
    newest = datetime(2026, 12, 4, 9, 15, 0, 123456, tzinfo=UTC)
    snap = eazy(**{"sensor.tesla_odometer": FakeState("1", last_updated=newest)})[0]
    assert snap["measuredAt"] == "2026-12-04T09:15:00Z"


@pytest.mark.parametrize("bad", ["unknown", "unavailable", "", "abc"])
def test_eazy_unusable_soc_drops_only_that_field(bad):
    snap = eazy(**{"sensor.tesla_battery_level": FakeState(bad)})[0]
    assert "stateOfChargePercent" not in snap
    assert snap["chargeLimitPercent"] == 80.0
    assert snap["odometerKm"] == 12345.6


def test_eazy_unknown_state_drops_is_charging():
    snap = eazy(**{"sensor.tesla_state": FakeState("unknown")})[0]
    assert "isCharging" not in snap


def test_eazy_unavailable_plug_drops_is_plugged_in():
    snap = eazy(**{"binary_sensor.tesla_plugged_in": FakeState("unavailable")})[0]
    assert "isPluggedIn" not in snap


def test_eazy_charging_state_is_charging():
    snap = eazy(**{"sensor.tesla_state": FakeState("charging")})[0]
    assert snap["isCharging"] is True


@pytest.mark.parametrize(
    "entity, value, field",
    [
        ("sensor.tesla_battery_level", "101", "stateOfChargePercent"),
        ("sensor.tesla_charger_power", "-1", "chargingPowerKw"),
        ("sensor.tesla_time_to_full_charge", "200", "timeToCompleteChargeMinutes"),
        ("sensor.tesla_charge_limit_soc", "100.5", "chargeLimitPercent"),
        ("sensor.tesla_est_battery_range", "2001", "estimatedRangeKm"),
        ("sensor.tesla_odometer", "-5", "odometerKm"),
    ],
)
def test_eazy_out_of_range_is_dropped_not_clamped(entity, value, field):
    snap = eazy(**{entity: FakeState(value)})[0]
    assert field not in snap


def test_eazy_range_limits_are_inclusive():
    snap = eazy(
        **{
            "sensor.tesla_battery_level": FakeState("100"),
            "sensor.tesla_charger_power": FakeState("4000"),
            "sensor.tesla_time_to_full_charge": FakeState("168"),
        }
    )[0]
    assert snap["stateOfChargePercent"] == 100.0
    assert snap["chargingPowerKw"] == 4000.0
    assert snap["timeToCompleteChargeMinutes"] == 10080


def test_eazy_no_position_while_charging_and_its_time_not_used():
    later = T0 + timedelta(hours=1)
    snap = eazy(
        **{
            "sensor.tesla_state": FakeState("charging"),
            "device_tracker.tesla_location": FakeState(
                "home", {"latitude": 59.3, "longitude": 18.0}, last_updated=later
            ),
        }
    )[0]
    assert "position" not in snap
    assert snap["measuredAt"] == "2026-12-04T09:00:00Z"


def test_eazy_position_time_counts_when_sent():
    later = T0 + timedelta(hours=1)
    snap = eazy(
        **{
            "device_tracker.tesla_location": FakeState(
                "home", {"latitude": 59.3, "longitude": 18.0}, last_updated=later
            )
        }
    )[0]
    assert snap["measuredAt"] == "2026-12-04T10:00:00Z"


@pytest.mark.parametrize(
    "attributes",
    [
        {"latitude": 0, "longitude": 0},
        {"longitude": 18.0},
        {"latitude": 59.3},
        {},
        {"latitude": 91, "longitude": 18.0},
        {"latitude": 59.3, "longitude": -181},
    ],
)
def test_eazy_unusable_position_is_left_out(attributes):
    snap = eazy(**{"device_tracker.tesla_location": FakeState("home", attributes)})[0]
    assert "position" not in snap


def test_eazy_zero_latitude_alone_is_a_real_position():
    snap = eazy(
        **{"device_tracker.tesla_location": FakeState("home", {"latitude": 0, "longitude": 18.0})}
    )[0]
    assert snap["position"] == {"latitude": 0.0, "longitude": 18.0}


def test_eazy_everything_unavailable_gives_no_snapshot():
    states = {eid: FakeState("unavailable") for eid in eazy_states()}
    assert render_snapshots(EAZY, states) == []


# ------------------------------------------------------------- Delphine

DELPHINE = "chargenode_telemetry_delphine"
T_SOC = datetime(2026, 12, 4, 8, 0, 0, tzinfo=UTC)
T_LIMIT = datetime(2026, 12, 4, 9, 0, 0, tzinfo=UTC)
T_PORT = datetime(2026, 12, 4, 9, 30, 0, tzinfo=UTC)
T_POWER = datetime(2026, 12, 4, 9, 20, 0, 123456, tzinfo=UTC)


def delphine_states(**overrides):
    states = {
        "sensor.byd_dolphin_soc": FakeState("64", last_changed=T_SOC),
        "input_number.zoe_soc_upper_limit": FakeState("80.0", last_changed=T_LIMIT),
        "sensor.chargenode_port2_state": FakeState("3", last_changed=T_PORT),
        "sensor.template_zoe_charging_power": FakeState("7.2", last_changed=T_POWER),
    }
    states.update(overrides)
    return states


def delphine(states=None, last_triggered=None, platform="state"):
    this = {"attributes": {"last_triggered": last_triggered}}
    return render_snapshots(
        DELPHINE, states or delphine_states(), this=this, trigger={"platform": platform}
    )


SOC_PART = {"measuredAt": "2026-12-04T08:00:00Z", "stateOfChargePercent": 64.0}
LIMIT_PART = {"measuredAt": "2026-12-04T09:00:00Z", "chargeLimitPercent": 80.0}
CHARGER_PART = {
    "measuredAt": "2026-12-04T09:30:00Z",
    "isCharging": True,
    "isPluggedIn": True,
    "chargingPowerKw": 7.2,
}


def test_delphine_first_run_sends_all_three_parts():
    assert delphine() == [SOC_PART, LIMIT_PART, CHARGER_PART]


def test_delphine_limit_is_a_number_not_a_string():
    assert isinstance(delphine()[1]["chargeLimitPercent"], float)


def test_delphine_not_charging_leaves_out_plugged_in():
    states = delphine_states(
        **{
            "sensor.chargenode_port2_state": FakeState("1", last_changed=T_PORT),
            "sensor.template_zoe_charging_power": FakeState("0", last_changed=T_POWER),
        }
    )
    assert delphine(states)[2] == {
        "measuredAt": "2026-12-04T09:30:00Z",
        "isCharging": False,
        "chargingPowerKw": 0.0,
    }


def test_delphine_unavailable_port_drops_the_charger_part():
    states = delphine_states(
        **{"sensor.chargenode_port2_state": FakeState("unavailable", last_changed=T_PORT)}
    )
    assert delphine(states) == [SOC_PART, LIMIT_PART]


def test_delphine_unknown_soc_drops_the_soc_part():
    states = delphine_states(**{"sensor.byd_dolphin_soc": FakeState("unknown")})
    assert delphine(states) == [LIMIT_PART, CHARGER_PART]


def test_delphine_unusable_power_keeps_the_rest_of_the_charger_part():
    states = delphine_states(
        **{"sensor.template_zoe_charging_power": FakeState("unavailable", last_changed=T_POWER)}
    )
    assert delphine(states)[2] == {
        "measuredAt": "2026-12-04T09:30:00Z",
        "isCharging": True,
        "isPluggedIn": True,
    }


def test_delphine_charger_measured_at_is_newest_of_port_and_power():
    later = T_PORT + timedelta(minutes=5)
    states = delphine_states(
        **{"sensor.template_zoe_charging_power": FakeState("7.2", last_changed=later)}
    )
    assert delphine(states)[2]["measuredAt"] == "2026-12-04T09:35:00Z"


def test_delphine_everything_unavailable_gives_no_snapshot():
    states = {eid: FakeState("unavailable") for eid in delphine_states()}
    assert delphine(states) == []


CUTOFF = datetime(2026, 12, 4, 9, 0, 0, tzinfo=UTC)


def test_delphine_sends_only_parts_strictly_after_the_cutoff():
    # soc 08:00 is older, limit 09:00 equals the cutoff, charger 09:30 is newer
    assert delphine(last_triggered=CUTOFF) == [CHARGER_PART]


@pytest.mark.parametrize("cutoff", [CUTOFF, CUTOFF.isoformat()])
def test_delphine_cutoff_as_datetime_or_iso_string(cutoff):
    assert delphine(last_triggered=cutoff) == [CHARGER_PART]


def test_delphine_run_by_hand_ignores_the_cutoff():
    assert delphine(last_triggered=CUTOFF, platform=None) == [SOC_PART, LIMIT_PART, CHARGER_PART]
