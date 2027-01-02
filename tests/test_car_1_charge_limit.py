"""Tests for Eazy's charge limit: packages/car_1_charge_limit.yaml and the target sensor in templates/cars.yaml."""
from datetime import timedelta

import pytest

from test_chargenode_telemetry import T0, FakeState, _environment, _States
from test_templates import load_yaml

LIMIT = "input_number.car_1_soc_limit"
CAR_LIMIT = "number.eazy_grans_for_laddning"
TARGET = "sensor.car_1_soc_target"
SOC = "sensor.tesla_battery_level"


def automation(automation_id):
    for item in load_yaml("packages/car_1_charge_limit.yaml")["automation"]:
        if item["id"] == automation_id:
            return item
    raise AssertionError(f"automation {automation_id} not found")


def render(template, states, trigger=None, **variables):
    env = _environment()
    env.filters["int"] = lambda value, default=0: int(float(value)) if _is_number(value) else default
    env.tests["is_number"] = _is_number
    env.filters["is_number"] = _is_number
    env.globals.update(states=_States(states), now=lambda: T0, trigger=trigger, **variables)
    return env.from_string(template).render().strip()


def _is_number(value):
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def templates_pass(conditions, states, trigger=None):
    found = [c["value_template"] for c in conditions if c["condition"] == "template"]
    assert found
    return all(render(t, states, trigger) == "True" for t in found)


def change(old, new):
    return {"from_state": FakeState(old) if old is not None else None, "to_state": FakeState(new)}


def test_helper_goes_down_to_40_and_has_no_initial():
    helper = load_yaml("packages/car_1_charge_limit.yaml")["input_number"]["car_1_soc_limit"]
    assert (helper["min"], helper["max"], helper["step"]) == (40, 100, 10)
    assert "initial" not in helper


# ------------------------------------------------------------ target sensor


def target_sensor():
    for group in load_yaml("templates/cars.yaml"):
        for sensor in group.get("sensor", []):
            if sensor.get("unique_id") == "car_1_soc_target":
                return sensor
    raise AssertionError("target sensor not found")


def test_target_follows_the_helper_not_the_car():
    states = {LIMIT: FakeState("40.0"), "sensor.tesla_charge_limit_soc": FakeState("80")}
    assert render(target_sensor()["state"], states) == "40"
    assert render(target_sensor()["availability"], states) == "True"


def test_target_is_unavailable_without_a_limit():
    assert render(target_sensor()["availability"], {}) == "False"


# ---------------------------------------------------------------- HA -> car


@pytest.mark.parametrize("helper, sent", [("40.0", "50"), ("50.0", "50"), ("80.0", "80"), ("100.0", "100")])
def test_the_car_never_gets_less_than_50(helper, sent):
    action = next(a for a in automation("car_1_limit_to_car")["actions"] if "action" in a)
    assert action["action"] == "number.set_value"
    assert render(action["data"]["value"], {LIMIT: FakeState(helper)}) == sent


@pytest.mark.parametrize("old, new, runs", [("80.0", "40.0", True), (None, "40.0", False), ("unknown", "80.0", False)])
def test_a_restored_helper_is_not_sent(old, new, runs):
    conditions = automation("car_1_limit_to_car")["conditions"]
    assert templates_pass(conditions, {}, change(old, new)) is runs


# ---------------------------------------------------------------- car -> HA


@pytest.mark.parametrize(
    "helper, old, new, runs",
    [
        ("80.0", "80", "70", True),
        ("80.0", "80", "50", True),
        ("40.0", "50", "80", True),
        ("40.0", "80", "50", False),  # echo of the car's own minimum
        ("70.0", "80", "70", False),  # echo of our own change
        ("40.0", "unavailable", "80", False),  # MQTT reconnect
        ("80.0", "80", "unavailable", False),
    ],
)
def test_a_change_in_the_tesla_app_reaches_the_helper(helper, old, new, runs):
    states = {LIMIT: FakeState(helper, last_changed=T0 - timedelta(hours=1))}
    conditions = automation("car_1_limit_from_car")["conditions"]
    assert templates_pass(conditions, states, change(old, new)) is runs


def test_a_late_echo_does_not_undo_a_fresh_button_press():
    states = {LIMIT: FakeState("60.0", last_changed=T0 - timedelta(seconds=10))}
    conditions = automation("car_1_limit_from_car")["conditions"]
    assert not templates_pass(conditions, states, change("80", "70"))


# --------------------------------------------------------- stop below 50 %


@pytest.mark.parametrize(
    "soc, target, stops",
    [
        ("39", "40", False),
        ("40", "40", True),
        ("41", "40", True),
        ("50", "50", False),  # the car stops itself
        ("80", "80", False),
        ("unknown", "40", False),
        ("45", "unavailable", False),
    ],
)
def test_ha_stops_the_charge_only_below_the_cars_minimum(soc, target, stops):
    states = {SOC: FakeState(soc), TARGET: FakeState(target)}
    assert templates_pass(automation("car_1_stop_at_low_limit")["conditions"], states) is stops


# ------------------------------------------------------------------ cleanup


@pytest.mark.parametrize(
    "path", ["automations.yaml", "scripts.yaml", "rest.yaml", "templates/cars.yaml", "lovelace_manual.yaml"]
)
def test_the_old_forty_percent_mode_is_gone(path):
    text = str(load_yaml(path))
    for name in ("car_1_charge_forty", "tesla_charge_forty", "cn_charge_tesla_to_soc"):
        assert name not in text
