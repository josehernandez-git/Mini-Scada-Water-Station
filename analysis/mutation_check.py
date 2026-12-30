"""Break the control program on purpose, one line at a time, and see if the tests notice.

A test suite that still passes with a safety rule removed proves nothing about that rule.
Usage: python -m analysis.mutation_check
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
BREAKS = [
    ("Emergency stop ignored", "IF NOT diEstopOk THEN", "IF FALSE THEN"),
    ("Emergency stop cleared from the screen", "ELSIF xReset THEN\n  xEstop", "ELSIF xAck THEN\n  xEstop"),
    ("Leak ignored", "IF tLeak.Q THEN", "IF FALSE THEN"),
    ("Valve stays open during a leak", "NOT xEstop AND NOT xLeak;", "NOT xEstop;"),
    ("High-high float ignored", "xHiHi := tHiHi.Q;", "xHiHi := FALSE;"),
    ("Low source tank ignored", "IF tDry.Q THEN", "IF FALSE THEN"),
    ("Pumps restart as soon as the source float lifts", "tWet(IN := diSourceOk, PT := T#10s)", "tWet(IN := diSourceOk, PT := T#1s)"),
    ("Pump without flow keeps running", "IF tNoFlow1.Q THEN", "IF FALSE THEN"),
    ("Standby pump does not take over", "xWant2 := xLagReq OR (xLeadReq AND xP1Fault);", "xWant2 := xLagReq;"),
    ("Broken sensor wire ignored", "xSensorBad := tSensor.Q;", "xSensorBad := FALSE;"),
    ("Frozen sensor ignored", "IF iStuck >= 200 THEN", "IF FALSE THEN"),
    ("Frozen sensor alarm cleared by acknowledging alone", "xStuckAck AND xStuckMoved THEN", "xStuckAck THEN"),
    ("Brief signal dropout reaches the level reading", "IF NOT xSignalBad THEN\n  IF xInit", "IF TRUE THEN\n  IF xInit"),
    ("Out-of-order setpoints accepted", "IF xSpOk THEN", "IF TRUE THEN"),
    ("Lead pump never alternates", "LEAD_PUMP := 3 - LEAD_PUMP;", "LEAD_PUMP := LEAD_PUMP;"),
    ("No rest between pump starts", "tOff1(IN := NOT doPump1, PT := T#5s)", "tOff1(IN := NOT doPump1, PT := T#100ms)"),
    ("Starts in Auto after power loss", "MODE_CMD := 0;  PUMP1_MAN", "MODE_CMD := 2;  PUMP1_MAN"),
]


def try_break(item):
    name, old, new = item
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "docs", "__pycache__", "*.db*"))
        path = copy / "plc" / "water_station.st"
        text = path.read_text()
        if text.count(old) != 1:
            raise SystemExit(f"{name}: the line to break was not found exactly once")
        path.write_text(text.replace(old, new))
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                             cwd=copy, capture_output=True, text=True)
        if run.returncode not in (0, 1):
            raise SystemExit(run.stdout + run.stderr)
        failed = [line.split("::")[1].split(" ")[0] for line in run.stdout.splitlines() if line.startswith("FAILED")]
        return dict(broken=name, noticed=run.returncode == 1, first_failing_test=failed[0] if failed else None)


if __name__ == "__main__":
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        results = list(pool.map(try_break, BREAKS))
    Path(__file__).with_name("mutation_check.json").write_text(json.dumps(results, indent=1) + "\n")
    for r in results:
        print("noticed" if r["noticed"] else "MISSED ", r["broken"], "->", r["first_failing_test"])
    print(sum(r["noticed"] for r in results), "of", len(results), "noticed")
    sys.exit(0 if all(r["noticed"] for r in results) else 1)
