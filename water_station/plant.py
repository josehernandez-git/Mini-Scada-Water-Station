"""The simulated physical station: two tanks, two pumps, a valve and the sensors.

Sizes match the bench build in the guide. All water values are estimates until the
real station is measured, so treat simulated flow rates as placeholders.
"""
import math
import random

TOWER_AREA_M2 = 0.0415       # 2 gallon bucket, about 23 cm across
FULL_DEPTH_M = 0.20          # the 100 % mark
TOWER_FULL_L = TOWER_AREA_M2 * FULL_DEPTH_M * 1000
HIGH_HIGH_L = TOWER_FULL_L * 1.04
OVERFLOW_L = TOWER_FULL_L * 1.08
TOTAL_WATER_L = 15.0
SOURCE_LOW_L = 3.0           # float trips here
PUMP_LOSES_PRIME_L = 1.0
PUMP_MAX_LPM = 4.0           # 240 L/h rating with no lift
PUMP_MAX_HEAD_M = 3.0
LIFT_M = 1.0
PIPE_FACTOR = 0.85
VALVE_LPM = 3.4              # with the tower full
TOWER_HEIGHT_M = 0.5         # outlet above the source tank
SENSOR_RANGE_M = 1.0         # 4 mA at 0 m, 20 mA at 1 m
LOOP_OHMS = 1 / (1 / 500 + 1 / 8900)   # 500 ohm resistor beside the PLC input


class Plant:
    def __init__(self, seed=None, start_pct=60):
        self.random = random.Random(seed)
        self.tower = TOWER_FULL_L * start_pct / 100
        self.source = TOTAL_WATER_L - self.tower
        self.tray = 0.0
        self.flow = [0.0, 0.0]
        self.out = 0.0
        self.faults = dict(PUMP1_FAIL=0, PUMP2_FAIL=0, SENSOR_FAIL=0, SENSOR_STUCK=0, LEAK=0,
                           SOURCE_EMPTY=0, ESTOP=0, RESET_BUTTON=0)
        self.last_milliamps = 4.0
        self.held_back = 0.0     # water taken away by the SOURCE_EMPTY fault

    def total(self):
        return self.tower + self.source + self.tray + self.held_back

    def step(self, dt, pump1, pump2, valve):
        f = self.faults
        if f["ESTOP"]:           # the button cuts actuator power without asking the PLC
            pump1 = pump2 = valve = False
        if f["SOURCE_EMPTY"] and self.source > 2.0:
            self.held_back += self.source - 2.0
            self.source = 2.0
        elif not f["SOURCE_EMPTY"] and self.held_back:
            self.source += self.held_back
            self.held_back = 0.0
        if not f["LEAK"] and self.tray:   # fault cleared: mop up and pour it back
            self.source += self.tray
            self.tray = 0.0

        for n, on in enumerate((pump1, pump2)):
            works = on and not f[f"PUMP{n + 1}_FAIL"] and self.source > PUMP_LOSES_PRIME_L
            target = PUMP_MAX_LPM * (1 - LIFT_M / PUMP_MAX_HEAD_M) * PIPE_FACTOR if works else 0.0
            self.flow[n] += (target - self.flow[n]) * min(1, dt / 0.8)
            moved = min(self.flow[n] * dt / 60, self.source)
            self.source -= moved
            self.tower += moved

        head = TOWER_HEIGHT_M + self.tower / 1000 / TOWER_AREA_M2
        full = TOWER_HEIGHT_M + FULL_DEPTH_M
        self.out = VALVE_LPM * math.sqrt(head / full) if valve and self.tower > 0.02 else 0.0
        moved = min(self.out * dt / 60, self.tower)
        self.tower -= moved
        self.source += moved
        if f["LEAK"]:
            moved = min(1.0 * dt / 60, self.tower)
            self.tower -= moved
            self.tray += moved
        if self.tower > OVERFLOW_L:       # overflow pipe back to the source tank
            self.source += self.tower - OVERFLOW_L
            self.tower = OVERFLOW_L

    def level_pct(self):
        return 100 * self.tower / TOWER_FULL_L

    def inputs(self):
        f = self.faults
        depth = self.tower / 1000 / TOWER_AREA_M2
        if not f["SENSOR_STUCK"]:
            self.last_milliamps = 4 + 16 * depth / SENSOR_RANGE_M + self.random.gauss(0, 0.01)
        milliamps = 0.0 if f["SENSOR_FAIL"] else self.last_milliamps
        volts = max(0.0, min(10.0, milliamps * LOOP_OHMS / 1000))
        return dict(
            aiTower=int(volts / 10 * 65535),
            diSourceOk=self.source > SOURCE_LOW_L,
            diHighHighOk=self.tower < HIGH_HIGH_L,
            diEstopOk=not f["ESTOP"],
            diFlow1=self.flow[0] > 1.2,
            diFlow2=self.flow[1] > 1.2,
            diTrayDry=self.tray < 0.3,
            diReset=bool(f["RESET_BUTTON"]),
        )
