# Requirements and proof

Each requirement is written so that it can fail. "Test" names a function in
[tests/test_station.py](../tests/test_station.py). "Random faults" means the rule is also checked on
every scan of the [random fault runs](../analysis/fault_campaign.py). All of this proof comes from
simulation.

| ID | The station shall | Test | Random faults |
|---|---|---|---|
| R01 | power up in Off, with every output off | `test_powers_up_off` | |
| R02 | hold the tower between 30 % and 85 % in Auto under continuous demand | `test_auto_holds_level_for_an_hour_and_shares_starts` | |
| R03 | alternate the first pump, and add the second when one cannot keep up | `test_lead_pump_alternates_when_one_pump_is_enough`, `test_second_pump_joins_when_first_cannot_keep_up` | |
| R04 | stop a pump that has run 8 s without flow, and use the other instead | `test_failed_pump_is_replaced_and_needs_acknowledge` | yes |
| R05 | stop the pumps within 1.2 s of the source float dropping, and wait 10 s after it lifts | `test_source_low_stops_pumps_then_restarts` | yes |
| R06 | stop the pumps at the high-high float, before the overflow pipe | `test_high_high_float_stops_manual_pumping` | yes |
| R07 | stop the pumps and valve within 0.7 s of water in the drip tray | `test_leak_stops_everything` | yes |
| R08 | switch every water output off within 0.1 s of an emergency stop | `test_estop_needs_button_at_station` | yes |
| R09 | stay stopped until the reset button at the station is pressed | `test_estop_needs_button_at_station` | yes |
| R10 | raise an alarm and leave Auto pumping within 1.2 s of a broken level sensor wire | `test_broken_sensor_wire_stops_auto` | yes |
| R11 | detect a frozen level reading within 31 s of moving water | `test_frozen_sensor_is_noticed_before_the_tower_empties` | yes |
| R12 | never let the tower fall below 5 % without an alarm | | yes |
| R13 | refuse setpoints that are out of order and keep the last good set | `test_bad_setpoints_are_ignored` | |
| R14 | rest each pump 5 s between starts | `test_pump_rests_between_starts` | |
| R15 | keep controlling when the operator screen is gone | `test_control_continues_without_the_screen` | |
| R16 | show the operator when data is no longer live | `test_screen_reports_lost_plc` | |
| R17 | reject Modbus writes to status registers | `test_modbus_rules` | |
