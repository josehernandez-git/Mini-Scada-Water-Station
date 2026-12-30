# Hardware design (proposed, not built)

The simulator follows this design so the control program can later move to a real controller.
Nothing here has been bought, wired or tested. Treat it as a design study, not as instructions.

- **Controller:** Arduino Opta, a small industrial PLC with 8 inputs, 4 relays and Ethernet.
- **Power:** a sealed 24 V plug-in adapter. No household voltage inside the project.
- **Water:** 15 L moving in a closed loop between a source bucket and a raised 9 L tower bucket.
- **Emergency stop:** one contact cuts pump and valve power directly, without the program. A second
  contact tells the PLC.
- **Fail-safe wiring:** each protective switch is closed when healthy, so a cut wire stops the pumps.

| Terminal | Name | Connected to |
|---|---|---|
| I1 | `aiTower` | 4-20 mA level transmitter across a 500 ohm resistor |
| I2 | `diSourceOk` | Source tank low float |
| I3 | `diHighHighOk` | Tower high-high float |
| I4 | `diEstopOk` | Emergency stop, second contact |
| I5, I6 | `diFlow1`, `diFlow2` | Pump flow switches |
| I7 | `diTrayDry` | Drip tray float |
| I8 | `diReset` | Reset button |
| Q1, Q2 | `doPump1`, `doPump2` | Pumps, fed through the emergency stop |
| Q3 | `doValve` | Demand valve, fed through the emergency stop |
| Q4 | `doAlarm` | Alarm lamp |

## What has to be settled on real hardware

- Whether the program compiles unchanged in Arduino PLC IDE.
- How the analog input is scaled. The program assumes 0-10 V reads as 0-65535.
- Whether the PLC's status registers can be written and read as `plc/tags.csv` expects.
- Real pump flow. The simulator assumes about 2.3 L/min per pump.
