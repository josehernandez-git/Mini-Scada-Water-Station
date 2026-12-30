"""Throw random faults at the station and check that the safety rules always hold.

Each scenario is 10 simulated minutes in Auto with random demand, one or two random faults
and an operator who repairs, resets and acknowledges some time later. The rules are checked
on every 100 ms scan against the true state of the simulated plant, not against what the
PLC believes. Usage: python -m analysis.fault_campaign [scenarios] [first seed]
"""
import json
import random
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from water_station import plant as P
from water_station.station import TAGS, Station

A = {t["name"]: int(t["address"]) for t in TAGS}
FAULTS = ["PUMP1_FAIL", "PUMP2_FAIL", "SENSOR_FAIL", "SENSOR_STUCK", "LEAK", "SOURCE_EMPTY", "ESTOP"]
SCANS = 6000

# rule: (requirement, longest time in seconds that the bad condition may last)
RULES = {
    "pump 1 on without flow": ("R04", 8.2),
    "pump 2 on without flow": ("R04", 8.2),
    "pump on with source low": ("R05", 1.2),
    "anything on with tray wet": ("R07", 0.7),
    "anything on after emergency stop": ("R08", 0.1),
    "restart before the reset button": ("R09", 0.0),
    "tower at the overflow": ("R06", 0.0),
    "broken sensor wire without alarm": ("R10", 1.2),
    "frozen sensor without alarm": ("R11", 31.0),
    "tower below 5 % without alarm": ("R12", 0.0),
}


def scenario(seed, source=None):
    rng = random.Random(seed)
    s = Station(seed=seed, start_pct=rng.uniform(30, 85), source=source)
    s.write(A["MODE_CMD"], [2])
    events = {}
    t = 0
    valve = rng.random() < 0.5
    while t < SCANS:
        events.setdefault(t, []).append(("valve", valve))
        t += int(rng.uniform(300, 2400))
        valve = not valve
    chosen = rng.sample(FAULTS, rng.choice([1, 2]))
    for name in chosen:
        start = int(rng.uniform(300, 3000))
        repair = start + int(rng.uniform(100, 2400))
        reset = repair + int(rng.uniform(20, 600))
        events.setdefault(start, []).append((name, 1))
        events.setdefault(repair, []).append((name, 0))
        events.setdefault(reset, []).append(("RESET_BUTTON", 1))
        events.setdefault(reset + 3, []).append(("RESET_BUTTON", 0))

    v, plant, f = s.v, s.plant, s.plant.faults
    lasted, worst, failed = Counter(), Counter(), []
    stopped = False          # emergency stop pressed and not yet reset
    frozen_level = None
    for n in range(SCANS):
        for name, x in events.get(n, []):
            if name == "valve":
                s.write(A["VALVE_CMD"], [int(x)])
            else:
                f[name] = x
        s.scan()
        pumps = v["doPump1"] or v["doPump2"]
        any_on = pumps or v["doValve"]
        alarms = v["ALARM_ACTIVE"]
        if f["ESTOP"]:
            stopped = True
        elif f["RESET_BUTTON"]:
            stopped = False
        # Frozen sensor: count time with water moving after the true level has left the reading.
        if not f["SENSOR_STUCK"]:
            frozen_level = plant.level_pct()
        moving = max(plant.flow) > 1.2 or plant.out > 0
        frozen = (f["SENSOR_STUCK"] and not f["SENSOR_FAIL"] and moving and any_on
                  and abs(plant.level_pct() - frozen_level) > 2 and not alarms & 1024)
        now = {
            "pump 1 on without flow": v["doPump1"] and plant.flow[0] <= 1.2,
            "pump 2 on without flow": v["doPump2"] and plant.flow[1] <= 1.2,
            "pump on with source low": pumps and plant.source <= P.SOURCE_LOW_L,
            "anything on with tray wet": any_on and plant.tray >= 0.3,
            "anything on after emergency stop": any_on and f["ESTOP"],
            "restart before the reset button": any_on and stopped and not f["ESTOP"],
            "tower at the overflow": plant.tower >= P.OVERFLOW_L,
            "broken sensor wire without alarm": f["SENSOR_FAIL"] and not alarms & 256,
            "frozen sensor without alarm": frozen,
            "tower below 5 % without alarm": plant.level_pct() < 5 and not alarms and not v["ALARM_UNACK"],
        }
        for rule, bad in now.items():
            lasted[rule] = lasted[rule] + 1 if bad else 0
            worst[rule] = max(worst[rule], lasted[rule])
    for rule, (_, limit) in RULES.items():
        if worst[rule] > round(limit * 10):
            failed.append(rule)
    return seed, chosen, dict(worst), failed


def main(count, first=0):
    with Pool() as pool:
        results = pool.map(scenario, range(first, first + count), chunksize=5)
    injected = Counter(name for r in results for name in r[1])
    failures = [(r[0], r[1], r[3]) for r in results if r[3]]
    out = dict(
        scenarios=count, first_seed=first, simulated_hours=round(count * SCANS / 36000, 1), scans=count * SCANS,
        faults_injected=dict(sorted(injected.items())), scenarios_with_a_broken_rule=len(failures),
        rules={rule: dict(requirement=req, limit_s=limit,
                          longest_seen_s=max(r[2].get(rule, 0) for r in results) / 10)
               for rule, (req, limit) in RULES.items()},
        failures=failures[:20])
    Path(__file__).with_name("fault_campaign.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return not failures


if __name__ == "__main__":
    numbers = [int(x) for x in sys.argv[1:]] or [500]
    sys.exit(0 if main(*numbers) else 1)
