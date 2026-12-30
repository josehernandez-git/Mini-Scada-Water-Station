"""Draw the README charts. Needs matplotlib. Usage: python -m analysis.charts"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from water_station.station import TAGS, Station

HERE = Path(__file__).parent
OUT = HERE.parent / "docs" / "images"
A = {t["name"]: int(t["address"]) for t in TAGS}
BLUE, INK, SOFT, GRID = "#257de0", "#191919", "#666666", "#dddddd"
plt.rcParams.update({"font.size": 11, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT,
                     "ytick.color": SOFT, "axes.edgecolor": GRID, "axes.spines.top": False,
                     "axes.spines.right": False, "savefig.dpi": 160, "savefig.bbox": "tight"})


def frozen_sensor():
    s = Station(seed=3, start_pct=78)
    s.write(A["MODE_CMD"], [2])
    s.write(A["VALVE_CMD"], [1])
    t, true, shown, alarm = [], [], [], None
    for n in range(900):
        if n == 250:
            s.plant.faults["SENSOR_STUCK"] = 1
        s.scan()
        t.append(n / 10)
        true.append(s.plant.level_pct())
        shown.append(s.v["LEVEL_PCT10"] / 10)
        if alarm is None and s.v["ALARM_ACTIVE"] & 1024:
            alarm = n / 10
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.plot(t, true, color=BLUE, lw=2)
    ax.plot(t, shown, color=INK, lw=2, ls="--")
    ax.axvline(25, color=SOFT, lw=1)
    ax.axvline(alarm, color=SOFT, lw=1)
    ax.text(24, 6, "sensor freezes", ha="right", color=SOFT)
    ax.text(alarm + 1, 6, f"alarm after {alarm - 25:.0f} s", color=SOFT)
    ax.text(t[-1] + 1, shown[-1], "what the sensor says", va="center")
    ax.text(t[-1] + 1, true[-1], "true level", va="center")
    ax.set(xlabel="Seconds", ylabel="Tower level, %", ylim=(0, 100), xlim=(0, 90))
    ax.set_title("A frozen sensor looks healthy while the tower empties", loc="left", fontweight="bold")
    ax.grid(axis="y", color=GRID, lw=.8)
    fig.savefig(OUT / "frozen-sensor.png")


def setpoints():
    rows = json.loads((HERE / "setpoint_study.json").read_text())
    fig, ax = plt.subplots(figsize=(8, 3.8))
    for r in rows:
        x = r["reserve_minutes_at_lowest"][0] * 60
        y, lo, hi = r["starts_per_hour"]
        ax.errorbar(x, y, yerr=[[y - lo], [hi - y]], color=BLUE, marker="o", ms=8, lw=2, capsize=4)
        ax.annotate(f"start at {r['first_pump_starts_at_pct']:.0f} %", (x, y), (10, -4), textcoords="offset points")
    ax.set(xlabel="Seconds of supply left at the lowest level, if both pumps were lost",
           ylabel="Pump starts per hour", ylim=(0, 36), xlim=(38, 98))
    ax.set_title("More water in reserve costs more pump starts", loc="left", fontweight="bold")
    ax.grid(axis="y", color=GRID, lw=.8)
    fig.savefig(OUT / "setpoint-tradeoff.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    frozen_sensor()
    setpoints()
