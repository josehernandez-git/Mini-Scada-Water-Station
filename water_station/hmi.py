"""Operator screen and data historian. It talks to the PLC only through Modbus TCP, so the
same program works with the simulator and with the real PLC (--plc-host)."""
import argparse
import csv
import io
import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .modbus import Client, ModbusError
from .station import SIM_BASE, SIM_NAMES, SIM_WRITABLE, TAGS

HERE = Path(__file__).parent
ROOT = HERE.parent
ALARMS = ["Tower level low", "Tower level high", "Tower high-high float", "Source tank low",
          "Pump 1 no flow", "Pump 2 no flow", "Emergency stop", "Water in drip tray",
          "Level sensor failed", "Setpoints out of order", "Level signal stuck"]
BY_NAME = {t["name"]: t for t in TAGS}
STATUS = [t["name"] for t in TAGS if t["access"] == "R"]
COMMANDS = [t["name"] for t in TAGS if t["access"] == "RW"]
KEEP_DAYS = 30


class Hmi:
    def __init__(self, host, port, database, unit=255):
        self.client = Client(host, port, unit)
        self.lock = threading.Lock()        # one Modbus request at a time
        self.db_lock = threading.Lock()
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS samples (t REAL PRIMARY KEY, level REAL, pump1 INT, pump2 INT, valve INT);
            CREATE TABLE IF NOT EXISTS events (t REAL, kind TEXT, text TEXT);
            CREATE INDEX IF NOT EXISTS events_t ON events (t);""")
        self.values, self.sim, self.updated = {}, None, 0
        self.online, self.error = False, "Not connected yet"
        self.last_alarms, self.last_beat, self.beat_at, self.next_sample = None, None, 0, 0

    def event(self, kind, text):
        with self.db_lock, self.db:
            self.db.execute("INSERT INTO events VALUES (?,?,?)", (time.time(), kind, text))

    def poll(self):
        try:
            with self.lock:
                values = {}
                for names in (STATUS, COMMANDS):
                    start = int(BY_NAME[names[0]]["address"])
                    values.update(zip(names, self.client.read(start, len(names))))
                try:
                    sim = dict(zip(SIM_NAMES, self.client.read(SIM_BASE, len(SIM_NAMES))))
                except ModbusError:
                    sim = None
        except (OSError, ModbusError) as e:
            if self.online or not self.updated:
                self.event("comms", f"Lost contact with the PLC: {e}")
                self.updated = self.updated or 1
            self.online, self.error = False, str(e)
            return
        now = time.time()
        if values["HEARTBEAT"] != self.last_beat:
            self.last_beat, self.beat_at = values["HEARTBEAT"], now
        running = now - self.beat_at < 5
        if running and not self.online:
            self.event("comms", "Connected to the PLC")
        elif self.online and not running:
            self.event("comms", "The PLC answers but its program has stopped")
        self.online, self.error = running, "" if running else "The PLC program has stopped"
        self.values, self.sim, self.updated = values, sim, now
        active = values["ALARM_ACTIVE"]
        for bit, name in enumerate(ALARMS):
            was = (self.last_alarms or 0) >> bit & 1
            is_on = active >> bit & 1
            if is_on != was:
                self.event("alarm", name + (" (active)" if is_on else " (cleared)"))
        self.last_alarms = active
        if running and now >= self.next_sample:
            self.next_sample = now + 1
            with self.db_lock, self.db:
                self.db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?)", (
                    now, None if active & 256 else values["LEVEL_PCT10"] / 10, values["PUMP1_STATE"] == 1,
                    values["PUMP2_STATE"] == 1, values["VALVE_STATE"]))

    def loop(self):
        last_tidy = 0
        while True:
            try:
                self.poll()
                if time.time() - last_tidy > 3600:
                    last_tidy = time.time()
                    with self.db_lock, self.db:
                        for table in ("samples", "events"):
                            self.db.execute(f"DELETE FROM {table} WHERE t < ?",
                                            (last_tidy - KEEP_DAYS * 86400,))
            except sqlite3.Error as e:
                print("Historian error:", e)
            time.sleep(0.5)

    def write(self, name, value):
        if name in SIM_WRITABLE and self.sim is not None:
            address, low, high = SIM_BASE + SIM_NAMES.index(name), 0, 20
        elif name in COMMANDS:
            tag = BY_NAME[name]
            address, low, high = int(tag["address"]), int(tag["min"]), int(tag["max"])
        else:
            raise ValueError("unknown command")
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} must be a whole number from {low} to {high}")
        with self.lock:
            self.client.write(address, value)
        if name != "RESET_BUTTON" or value:
            self.event("simulator" if name in SIM_NAMES else "operator", f"{name} set to {value}")

    def query(self, sql, args=()):
        with self.db_lock:
            return self.db.execute(sql, args).fetchall()

    def state(self):
        return dict(online=self.online, error=self.error, updated=self.updated, values=self.values,
                    sim=self.sim, alarms=ALARMS,
                    events=self.query("SELECT t, kind, text FROM events ORDER BY t DESC LIMIT 40"))

    def history(self, minutes):
        rows = self.query("SELECT * FROM samples WHERE t > ? ORDER BY t", (time.time() - minutes * 60,))
        return rows[::max(1, len(rows) // 900)]


def make_handler(hmi, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Web(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, kind="application/json", code=200, extra=()):
            data = body if isinstance(body, bytes) else (
                body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") not in allowed_hosts:
                return self.send({"error": "wrong host"}, code=403)
            path, _, query = self.path.partition("?")
            if path == "/":
                self.send((HERE / "hmi.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/favicon.ico":
                self.send(b"", "image/x-icon")
            elif path == "/api/state":
                self.send(hmi.state())
            elif path == "/api/history":
                minutes = int(query) if query.isdigit() else 10
                self.send(hmi.history(max(1, min(1440, minutes))))
            elif path == "/history.csv":
                out = io.StringIO()
                w = csv.writer(out)
                w.writerow(["unix_time", "level_pct", "pump1", "pump2", "valve"])
                w.writerows(hmi.query("SELECT * FROM samples ORDER BY t"))
                self.send(out.getvalue(), "text/csv",
                          extra=[("Content-Disposition", "attachment; filename=history.csv")])
            else:
                self.send({"error": "not found"}, code=404)

        def do_POST(self):
            # The custom header stops other web pages from sending commands.
            if self.headers.get("Host") not in allowed_hosts or self.headers.get("X-HMI") != "1":
                return self.send({"error": "refused"}, code=403)
            if self.path != "/api/write":
                return self.send({"error": "not found"}, code=404)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 1000:
                    raise ValueError("too long")
                ask = json.loads(self.rfile.read(size))
                hmi.write(ask["name"], ask["value"])
                self.send({"ok": True})
            except (ValueError, KeyError, TypeError) as e:
                self.send({"error": str(e)}, code=400)
            except (OSError, ModbusError) as e:
                self.send({"error": f"PLC: {e}"}, code=502)
    return Web


def start(host="127.0.0.1", port=5020, web_port=8080, database=ROOT / "history.db", unit=255):
    hmi = Hmi(host, port, database, unit)
    threading.Thread(target=hmi.loop, daemon=True).start()
    web = ThreadingHTTPServer(("127.0.0.1", web_port), make_handler(hmi, web_port))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    return hmi, web


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plc-host", default="127.0.0.1")
    p.add_argument("--plc-port", type=int, default=5020, help="use 502 for the real PLC")
    p.add_argument("--web-port", type=int, default=8080)
    a = p.parse_args()
    start(a.plc_host, a.plc_port, a.web_port)
    print(f"Operator screen: http://localhost:{a.web_port}   Press Ctrl+C to stop.")
    threading.Event().wait()
