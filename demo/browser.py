"""Runs the station and the operator screen inside a web page (see index.html).

A browser cannot open network sockets, so here the screen reads the registers directly
instead of over Modbus TCP. Everything else is the same code as the desktop version."""
import json
import time

from water_station.hmi import BY_NAME, Hmi
from water_station.modbus import ModbusError
from water_station.station import Station

station = Station(start_pct=60)


class DirectClient:
    def read(self, start, count):
        try:
            return station.read(start, count)
        except KeyError:
            raise ModbusError("no such register")

    def write(self, address, value):
        try:
            station.write(address, [value])
        except KeyError:
            raise ModbusError("this register is read-only")


screen = Hmi("", 0, ":memory:")
screen.client = DirectClient()
station.write(int(BY_NAME["MODE_CMD"]["address"]), [2])
station.write(int(BY_NAME["VALVE_CMD"]["address"]), [1])
station.speed = 5
last = time.time()


def advance():
    """Move the simulation up to the current time. A tab left in the background skips ahead."""
    global last
    now = time.time()
    scans = int(min(now - last, 2) * 10)
    if scans or now - last > 2:
        last = now if now - last > 2 else last + scans / 10
    for _ in range(scans * station.speed):
        station.scan()
    screen.poll()


def request(path, body=""):
    try:
        if path == "/api/write":
            ask = json.loads(body)
            screen.write(ask["name"], ask["value"])
            return json.dumps({"ok": True})
        if path.startswith("/api/history"):
            return json.dumps(screen.history(int(path.split("?")[1])))
        return json.dumps(screen.state())
    except (ValueError, KeyError, ModbusError) as e:
        return json.dumps({"error": str(e)})


advance()
