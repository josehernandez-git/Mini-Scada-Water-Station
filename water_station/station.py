"""The simulated station: runs the PLC program against the simulated plant and
serves its registers over Modbus TCP, the way the real PLC will."""
import csv
import threading
import time
from pathlib import Path

from .modbus import Server
from .plant import Plant
from .st_runtime import Program

HERE = Path(__file__).parent
ROOT = HERE.parent
SCAN_MS = 100
SIM_BASE = 900      # simulator-only registers: a real PLC does not have these
FAULT_NAMES = ["PUMP1_FAIL", "PUMP2_FAIL", "SENSOR_FAIL", "SENSOR_STUCK", "LEAK", "SOURCE_EMPTY",
               "ESTOP", "RESET_BUTTON"]
SIM_WRITABLE = FAULT_NAMES + ["SPEED"]
SIM_NAMES = SIM_WRITABLE + ["SOURCE_ML", "FLOW_IN_ML", "FLOW_OUT_ML"]


def load(name):
    with open(ROOT / "plc" / name, newline="") as f:
        return list(csv.DictReader(f))


TAGS = load("tags.csv")
IO = load("io_map.csv")


class Station:
    def __init__(self, seed=None, start_pct=60, speed=1, source=None):
        shared = {t["name"]: t["type"] for t in TAGS} | {t["name"]: t["type"] for t in IO}
        self.program = Program(source or (ROOT / "plc" / "water_station.st").read_text(), shared)
        self.v = self.program.v
        self.plant = Plant(seed, start_pct)
        self.speed = speed
        self.lock = threading.Lock()
        self.by_address = {int(t["address"]): t for t in TAGS}
        self.scan()

    def scan(self):
        v = self.v
        self.plant.step(SCAN_MS / 1000, v["doPump1"], v["doPump2"], v["doValve"])
        v.update(self.plant.inputs())
        self.program.scan(SCAN_MS)

    def run_for(self, seconds):
        for _ in range(round(seconds * 1000 / SCAN_MS)):
            self.scan()

    # Modbus side
    def sim_values(self):
        p = self.plant
        return [p.faults[n] for n in FAULT_NAMES] + [
            self.speed, round(p.source * 1000), round(sum(p.flow) * 1000), round(p.out * 1000)]

    def read(self, start, count):
        with self.lock:
            if SIM_BASE <= start < SIM_BASE + len(SIM_NAMES):
                values = self.sim_values()[start - SIM_BASE:][:count]
                if len(values) < count:
                    raise KeyError
                return values
            return [self.v[self.by_address[a]["name"]] for a in range(start, start + count)]

    def write(self, start, values):
        with self.lock:
            if SIM_BASE <= start and start + len(values) <= SIM_BASE + len(SIM_WRITABLE):
                for name, x in zip(SIM_NAMES[start - SIM_BASE:], values):
                    if name == "SPEED":
                        self.speed = max(1, min(20, x))
                    else:
                        self.plant.faults[name] = int(x != 0)
                return
            tags = [self.by_address[a] for a in range(start, start + len(values))]
            if any(t["access"] != "RW" for t in tags):
                raise KeyError
            for t, x in zip(tags, values):
                self.v[t["name"]] = x

    def serve(self, host="127.0.0.1", port=5020):
        server = Server((host, port), self)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=self.loop, daemon=True).start()
        return server

    def loop(self):
        due = time.monotonic()
        while True:
            with self.lock:
                for _ in range(self.speed):
                    self.scan()
            due = max(due + SCAN_MS / 1000, time.monotonic() - 1)
            time.sleep(max(0, due - time.monotonic()))


if __name__ == "__main__":
    Station().serve()
    print("Simulated PLC on 127.0.0.1:5020. Press Ctrl+C to stop.")
    threading.Event().wait()
