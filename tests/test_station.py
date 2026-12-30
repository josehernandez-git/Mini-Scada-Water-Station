"""Acceptance tests. Each one runs the real PLC program file against the simulated plant."""
import json
import re
import time
import urllib.request

import pytest

from water_station import hmi
from water_station.modbus import Client, ModbusError
from water_station.station import IO, SIM_BASE, SIM_NAMES, TAGS, Station
from water_station.st_runtime import Program, STError

A = {t["name"]: int(t["address"]) for t in TAGS}
LOW, HIGH, HIHI, DRY, P1F, P2F, ESTOP, LEAK, SENSOR, BADSP, STUCK = (1 << n for n in range(11))


def make(mode=2, valve=0, start=60, **sp):
    s = Station(seed=7, start_pct=start)
    s.write(A["MODE_CMD"], [mode])
    s.write(A["VALVE_CMD"], [valve])
    for k, x in sp.items():
        s.write(A[k], [x])
    s.scan()
    return s


def press_reset(s):
    s.plant.faults["RESET_BUTTON"] = 1
    s.run_for(0.3)
    s.plant.faults["RESET_BUTTON"] = 0
    s.run_for(0.3)


def test_powers_up_off():
    s = Station(seed=7, start_pct=10)
    s.run_for(60)
    assert s.v["MODE_STATE"] == 0 and not (s.v["doPump1"] or s.v["doPump2"] or s.v["doValve"])


def test_auto_holds_level_for_an_hour_and_shares_starts():
    s = make(valve=1)
    s.run_for(120)
    levels = []
    for _ in range(3600):
        s.run_for(1)
        levels.append(s.plant.level_pct())
    assert min(levels) > 30 and max(levels) < 85
    assert s.v["ALARM_ACTIVE"] == 0
    assert abs(s.v["PUMP1_STARTS"] - s.v["PUMP2_STARTS"]) <= 1 and s.v["PUMP1_STARTS"] > 3
    assert abs(s.plant.total() - 15) < 1e-6


def test_second_pump_joins_when_first_cannot_keep_up():
    s = make(valve=1)
    seen_one = seen_two = False
    for _ in range(300):
        s.run_for(1)
        n = s.v["doPump1"] + s.v["doPump2"]
        seen_one |= n == 1
        if n == 2 and not seen_two:
            seen_two = True
            assert s.v["LEVEL_PCT10"] <= 350
    assert seen_one and seen_two


def test_failed_pump_is_replaced_and_needs_acknowledge():
    s = make(start=45)
    s.plant.faults["PUMP1_FAIL"] = 1
    s.run_for(20)
    assert s.v["ALARM_ACTIVE"] & P1F and s.v["PUMP1_STATE"] == 2
    assert s.v["doPump2"] and not s.v["doPump1"]
    s.plant.faults["PUMP1_FAIL"] = 0
    s.run_for(30)
    assert s.v["PUMP1_STATE"] == 2
    s.write(A["ACK_CMD"], [1])
    s.run_for(1)
    assert s.v["PUMP1_STATE"] != 2 and s.v["ACK_CMD"] == 0


def test_source_low_stops_pumps_then_restarts():
    s = make(start=45)
    s.run_for(5)
    assert s.v["doPump1"]
    s.plant.faults["SOURCE_EMPTY"] = 1
    s.run_for(2)
    assert not s.v["doPump1"] and s.v["ALARM_ACTIVE"] & DRY
    s.plant.faults["SOURCE_EMPTY"] = 0
    s.run_for(8)
    assert not s.v["doPump1"]
    s.run_for(5)
    assert s.v["doPump1"] and s.v["ALARM_UNACK"] & DRY


def test_high_high_float_stops_manual_pumping():
    s = make(mode=1, start=90)
    s.write(A["PUMP1_MAN"], [1])
    s.run_for(180)
    assert s.v["ALARM_ACTIVE"] & HIHI and s.v["ALARM_UNACK"] & HIGH
    assert not s.v["doPump1"] and s.plant.level_pct() < 107


def test_estop_needs_button_at_station():
    s = make(valve=1, start=45)
    s.run_for(5)
    s.plant.faults["ESTOP"] = 1
    s.run_for(0.2)
    assert not (s.v["doPump1"] or s.v["doPump2"] or s.v["doValve"])
    press_reset(s)
    assert s.v["ALARM_ACTIVE"] & ESTOP          # still pressed
    s.plant.faults["ESTOP"] = 0
    s.write(A["ACK_CMD"], [1])
    s.run_for(10)
    assert s.v["ALARM_ACTIVE"] & ESTOP and not s.v["doPump1"]   # the screen cannot clear it
    press_reset(s)
    s.run_for(10)
    assert not s.v["ALARM_ACTIVE"] & ESTOP and s.v["doPump1"]


def test_leak_stops_everything():
    s = make(valve=1, start=45)
    s.plant.faults["LEAK"] = 1
    s.run_for(25)
    assert s.v["ALARM_ACTIVE"] & LEAK
    assert not (s.v["doPump1"] or s.v["doPump2"] or s.v["doValve"])


def test_broken_sensor_wire_stops_auto():
    s = make(start=45)
    s.run_for(5)
    s.plant.faults["SENSOR_FAIL"] = 1
    s.run_for(2)
    assert s.v["ALARM_ACTIVE"] == SENSOR and not s.v["doPump1"]
    s.write(A["ACK_CMD"], [1])
    s.run_for(5)
    s.plant.faults["SENSOR_FAIL"] = 0
    for _ in range(50):
        s.scan()
        assert not s.v["ALARM_ACTIVE"] & LOW     # a repaired wire must not look like an empty tank
    assert abs(s.v["LEVEL_PCT10"] / 10 - s.plant.level_pct()) < 3


def test_frozen_sensor_is_noticed_before_the_tower_empties():
    s = make(valve=1, start=70)
    s.plant.faults["SENSOR_STUCK"] = 1       # reads a healthy 70 % forever, so no pump would start
    s.run_for(25)
    assert s.v["ALARM_ACTIVE"] & STUCK and s.plant.level_pct() > 50
    s.write(A["ACK_CMD"], [1])
    s.run_for(1)
    assert s.v["ALARM_ACTIVE"] & STUCK       # still frozen, so acknowledging must not clear it
    s.plant.faults["SENSOR_STUCK"] = 0
    s.write(A["ACK_CMD"], [1])
    s.run_for(10)
    assert not s.v["ALARM_ACTIVE"] & STUCK


def test_sensor_frozen_at_empty_is_noticed_while_filling():
    s = make(valve=0, start=1)
    s.plant.faults["SENSOR_STUCK"] = 1
    s.run_for(40)
    assert s.v["ALARM_ACTIVE"] & STUCK and s.plant.level_pct() < 60


def test_empty_tower_with_one_weak_pump_is_not_called_a_frozen_sensor():
    s = make(valve=1, start=1)
    s.plant.faults["PUMP2_FAIL"] = 1         # one pump cannot beat the demand, so it stays empty
    s.run_for(300)
    assert not s.v["ALARM_ACTIVE"] & STUCK and s.v["doPump1"]


def test_still_water_is_not_mistaken_for_a_frozen_sensor():
    s = make(valve=0, start=70)
    s.run_for(1200)
    assert s.v["ALARM_ACTIVE"] == 0


def test_brief_signal_dropout_does_not_move_the_reading():
    s = make(mode=0, start=70)
    s.run_for(5)
    s.plant.faults["SENSOR_FAIL"] = 1
    for _ in range(8):                       # 0.8 s, too short to count as a broken wire
        s.scan()
        assert abs(s.v["LEVEL_PCT10"] - 700) < 20
    s.plant.faults["SENSOR_FAIL"] = 0
    s.run_for(2)
    assert s.v["ALARM_UNACK"] == 0


def test_lead_pump_alternates_when_one_pump_is_enough():
    s = make(start=60)
    for _ in range(4):
        s.write(A["VALVE_CMD"], [1])
        while not (s.v["doPump1"] or s.v["doPump2"]):
            s.scan()
        s.write(A["VALVE_CMD"], [0])
        while s.v["doPump1"] or s.v["doPump2"]:
            s.scan()
    assert (s.v["PUMP1_STARTS"], s.v["PUMP2_STARTS"]) == (2, 2)


def test_bad_setpoints_are_ignored():
    s = make(start=60)
    s.write(A["SP_STOP"], [100])
    s.run_for(1)
    assert s.v["ALARM_ACTIVE"] & BADSP
    s.plant.tower *= 0.8
    s.run_for(60)
    assert s.v["LEVEL_PCT10"] > 500 and s.v["doPump1"]      # still filling to the old 80 %
    s.run_for(120)
    assert s.v["LEVEL_PCT10"] > 780


def test_low_alarm_in_off_mode():
    s = make(mode=0, start=20)
    s.run_for(1)
    assert s.v["ALARM_ACTIVE"] == LOW and s.v["doAlarm"]


def test_pump_rests_between_starts():
    s = make(mode=1, start=30)
    s.run_for(6)
    s.write(A["PUMP1_MAN"], [1])
    s.run_for(1)
    assert s.v["doPump1"]
    s.write(A["PUMP1_MAN"], [0])
    s.run_for(1)
    s.write(A["PUMP1_MAN"], [1])
    s.run_for(3)
    assert not s.v["doPump1"]
    s.run_for(2)
    assert s.v["doPump1"]


@pytest.mark.parametrize("body,message", [
    ("a := 1.5;", "needs INT"), ("a := a + 1.0;", "cannot combine"), ("IF a THEN a := 1; END_IF;", "needs BOOL"),
    ("zz := 1;", "not declared"), ("a := 1", "expected"),
])
def test_program_loader_rejects_mistakes(body, message):
    with pytest.raises(STError, match=message):
        Program(f"PROGRAM main VAR a : INT; END_VAR {body} END_PROGRAM", {})


def test_overflow_is_caught():
    p = Program("PROGRAM main VAR a : INT; END_VAR a := a + 20000; END_PROGRAM", {})
    p.scan(100)
    with pytest.raises(STError, match="overflows"):
        p.scan(100)


@pytest.fixture
def live(tmp_path):
    s = Station(seed=7, start_pct=45)
    plc = s.serve(port=0)
    screen = hmi.Hmi("127.0.0.1", plc.server_address[1], tmp_path / "h.db")
    web = hmi.ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = web.server_address[1]
    web.RequestHandlerClass = hmi.make_handler(screen, port)
    hmi.threading.Thread(target=web.serve_forever, daemon=True).start()
    yield s, plc, screen, port
    web.shutdown()
    plc.shutdown()


def post(port, body, headers=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/write", json.dumps(body).encode(),
                               {"X-HMI": "1"} if headers is None else headers)
    try:
        with urllib.request.urlopen(r) as f:
            return f.status
    except urllib.error.HTTPError as e:
        return e.code


def test_modbus_rules(live):
    s, plc, _, _ = live
    c = Client(*plc.server_address)
    assert len(c.read(25000, 16)) == 16
    c.write(A["CAL_MV_EMPTY"], -5)
    assert c.read(A["CAL_MV_EMPTY"], 1) == [-5]
    with pytest.raises(ModbusError):
        c.write(A["LEVEL_PCT10"], 1)        # status is read-only
    with pytest.raises(ModbusError):
        c.read(1, 1)
    c.close()


def test_screen_and_history(live):
    s, plc, screen, port = live
    assert post(port, {"name": "MODE_CMD", "value": 2}, headers={}) == 403
    screen.poll()
    assert post(port, {"name": "MODE_CMD", "value": 2}) == 200
    assert post(port, {"name": "MODE_CMD", "value": 7}) == 400
    assert post(port, {"name": "LEVEL_PCT10", "value": 7}) == 400
    time.sleep(0.4)
    screen.poll()
    assert screen.online and screen.values["MODE_STATE"] == 2
    assert len(screen.history(1)) >= 1
    assert any("MODE_CMD" in e[2] for e in screen.state()["events"])


def test_control_continues_without_the_screen(live):
    s, plc, screen, _ = live
    s.write(A["MODE_CMD"], [2])
    s.write(SIM_BASE + SIM_NAMES.index("SPEED"), [20])
    time.sleep(1.5)                          # no screen is polling: about 30 s of plant time
    assert s.v["PUMP1_STATE"] == 1 or s.v["PUMP1_STARTS"] == 1


def test_screen_reports_lost_plc(live):
    s, plc, screen, _ = live
    screen.poll()
    screen.client.close()
    screen.client.address = ("127.0.0.1", 1)
    screen.poll()
    assert not screen.online and screen.error


def test_every_name_in_the_tables_is_used():
    text = (hmi.ROOT / "plc" / "water_station.st").read_text()
    for row in TAGS + IO:
        assert row["name"] in text


def test_requirements_point_to_real_tests():
    text = (hmi.ROOT / "docs" / "requirements.md").read_text()
    names = set(re.findall(r"`(test_\w+)`", text))
    assert len(names) >= 14
    assert not [n for n in names if n not in globals()]
