"""Start the simulated station and its operator screen together."""
import threading
from water_station import hmi
from water_station.station import Station

Station().serve()
hmi.start()
print("Operator screen: http://localhost:8080   Press Ctrl+C to stop.")
try:
    threading.Event().wait()
except KeyboardInterrupt:
    pass
