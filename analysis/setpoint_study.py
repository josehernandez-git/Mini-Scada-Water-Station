"""When should the first pump start? A trade between water in reserve and pump wear.

Every option faces the same 12 random demand patterns (one simulated hour each), so the
differences come from the setpoints and not from luck. Usage: python -m analysis.setpoint_study
"""
import json
import random
import statistics
from multiprocessing import Pool
from pathlib import Path

from water_station.plant import TOWER_FULL_L, VALVE_LPM
from water_station.station import TAGS, Station

A = {t["name"]: int(t["address"]) for t in TAGS}
STARTS = [400, 500, 600, 700]
STOP = 800
SEEDS = range(12)
T_95 = 2.201        # Student t, 11 degrees of freedom


def run(job):
    start, seed = job
    rng = random.Random(1000 + seed)
    s = Station(seed=seed, start_pct=70)
    for name, x in (("SP_LAG_START", start - 100), ("SP_LEAD_START", start), ("MODE_CMD", 2)):
        s.write(A[name], [x])
    valve, change, lowest = False, 0, 100.0
    for second in range(3600):
        if second >= change:
            valve = not valve
            change = second + rng.expovariate(1 / 240)      # 4 minutes on average
            s.write(A["VALVE_CMD"], [int(valve)])
        s.run_for(1)
        lowest = min(lowest, s.plant.level_pct())
    return start, s.v["PUMP1_STARTS"] + s.v["PUMP2_STARTS"], lowest


def interval(xs):
    mean = statistics.mean(xs)
    half = T_95 * statistics.stdev(xs) / len(xs) ** 0.5
    return [round(mean, 2), round(mean - half, 2), round(mean + half, 2)]


if __name__ == "__main__":
    with Pool() as pool:
        rows = pool.map(run, [(a, b) for a in STARTS for b in SEEDS], chunksize=1)
    out = []
    for start in STARTS:
        mine = [r for r in rows if r[0] == start]
        reserve = [r[2] / 100 * TOWER_FULL_L / VALVE_LPM for r in mine]
        out.append(dict(first_pump_starts_at_pct=start / 10, starts_per_hour=interval([r[1] for r in mine]),
                        lowest_level_pct=interval([r[2] for r in mine]),
                        reserve_minutes_at_lowest=interval(reserve)))
    Path(__file__).with_name("setpoint_study.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
