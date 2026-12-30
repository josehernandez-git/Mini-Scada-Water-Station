# Mini SCADA water station

A simulated water transfer station with industrial-style controls: two pumps fill a raised tank, a
PLC program decides when, and an operator watches alarms and trends on a live screen.

**[▶ Open the live demo](https://josehernandez-git.github.io/mini-scada-water-station/demo/)** and break
something. It runs in your browser, with nothing to install.

![Pump 1 loses flow, the alarm appears, and pump 2 takes over](docs/images/failover.gif)

> **This is a simulation.** The tanks, pumps, sensors and controller are software. The control program
> is written in a real PLC language, but it has not been run on a physical PLC, and the
> [hardware design](docs/hardware-design.md) has not been built.

## Results

| Question | Result, in simulation |
|---|---|
| Do the safety rules hold under random faults? | 1,000 random 10-minute runs, 167 simulated hours, no rule broken |
| Would the tests notice a broken safety rule? | 17 of 17 deliberate breaks to the control program were caught |
| How fast is a failed pump replaced? | Stopped after 8 s without flow, then the other pump takes over |
| How fast is a frozen level sensor found? | At most 28 s across those runs |

Each rule is listed with its proof in [requirements](docs/requirements.md).

### The fault that a normal alarm misses

A cut sensor wire is easy to detect, because the signal drops to zero. A frozen sensor is worse. It
keeps sending a normal-looking number while the tank empties, so the pumps never start.

![True level falls while the frozen sensor reads 62 %](docs/images/frozen-sensor.png)

The program compares the reading with what the water should be doing. If a pump has flow or the valve
is open and the level has not changed by 1 %, it raises an alarm.

Random testing shaped this check. Early versions passed every hand-written test, but random runs
found three gaps:

1. The first version waited 60 seconds, long enough for the tower to run almost dry with no alarm.
2. Acknowledging the alarm cleared it, even when the sensor was still frozen.
3. A sensor that froze while the tank was nearly empty was never checked.

After the fixes, the 1,000 runs in the table used random seeds that had not been used before.

### When should the first pump start?

Starting earlier keeps more water in reserve, but the pumps start more often, which wears them.

![Pump starts per hour against seconds of reserve](docs/images/setpoint-tradeoff.png)

Moving the start level from 50 % to 60 % adds about 14 seconds of reserve and about 3 starts per hour.
Bars show 95 % confidence intervals across 12 random demand patterns, and every option faced the same
patterns. The second pump starts 10 points lower in each case.

## How it works

```mermaid
flowchart LR
  P["Simulated plant<br/>water, pumps, sensors, faults"] -- "sensor signals" --> C["Control program<br/>Structured Text, 100 ms scan"]
  C -- "pump and valve relays" --> P
  C <-- "Modbus TCP" --> H["Operator screen<br/>alarms, setpoints, trends"]
  H --> D[("SQLite history")]
```

- **The control program** is one file, [`plc/water_station.st`](plc/water_station.st), written in
  Structured Text (IEC 61131-3), a standard PLC language.
- **A small runtime** reads that file and runs it on a PC, checking types as a PLC tool would. The
  program that is tested is the same text that would be loaded onto a controller.
- **The plant model** works out flows and levels ten times a second, and adds sensor noise and faults.
- **The operator screen** reaches the controller only through Modbus TCP, a common industrial
  protocol. If the screen stops, control carries on.

![Operator screen in normal running](docs/images/operator-screen.png)

## Run it yourself

You need Python 3.10 or newer. There is nothing else to install.

    python run_demo.py

Then open http://localhost:8080 and choose **Auto**.

    pip install pytest matplotlib
    python -m pytest                           # tests
    python -m analysis.mutation_check          # break the program on purpose
    python -m analysis.fault_campaign 100      # random faults (100 runs)
    python -m analysis.setpoint_study          # pump start level study
    python -m analysis.charts                  # redraw the charts

## Folder guide

| Folder | Contents |
|---|---|
| `plc/` | Control program, Modbus registers and terminal list |
| `water_station/` | Plant model, PLC runtime, Modbus, operator screen |
| `tests/` | Acceptance tests |
| `analysis/` | Random faults, deliberate breaks, setpoint study, with saved results |
| `demo/` | The browser version |
| `docs/` | Requirements and hardware design |

## Limits

- Tank sizes, flow rates and sensor noise are estimates, not measurements.
- The random runs cover seven kinds of fault, at most two at a time. Slow sensor drift is not covered.
- The runtime supports only the language features this program uses. It is not a certified compiler,
  and a real PLC tool may ask for changes.
- Modbus TCP has no passwords or encryption, so a real station belongs on its own network.
- The browser demo runs the same program but skips Modbus, because browsers cannot open that kind of
  connection.
- This is a learning project. It is not suitable for protecting people or equipment.

## License

[MIT](LICENSE)
