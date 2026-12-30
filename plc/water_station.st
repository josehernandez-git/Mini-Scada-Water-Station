(* Miniature water transfer station: lead/lag pump control with interlocks.
   IEC 61131-3 Structured Text. Run this program in a 100 ms cyclic task.
   Names in capitals are the Modbus registers in tags.csv.
   Names starting ai/di/do are the terminals in io_map.csv. *)
PROGRAM main
VAR
  xInit : BOOL;
  xReset : BOOL;            (* physical button was just pressed *)
  xAck : BOOL;              (* button or operator screen *)
  rMv : REAL;
  rLevel : REAL;
  rFilt : REAL;
  xSignalBad : BOOL;
  xSensorBad : BOOL;
  xStuck : BOOL;            (* level reading does not move when water does *)
  xStuckAck : BOOL;
  xMoving : BOOL;
  xStuckMoved : BOOL;
  rStuckRef : REAL;
  iStuck : INT;
  xSpOk : BOOL;
  iLow : INT;  iLag : INT;  iLead : INT;  iStop : INT;  iHigh : INT;
  xEstop : BOOL;  xLeak : BOOL;  xHiHi : BOOL;  xDry : BOOL;
  xP1Fault : BOOL;  xP2Fault : BOOL;
  xLeadReq : BOOL;  xLagReq : BOOL;  xLeadWas : BOOL;
  xWant1 : BOOL;  xWant2 : BOOL;  xPermit : BOOL;
  xP1Was : BOOL;  xP2Was : BOOL;
  xLowAlm : BOOL;  xHighAlm : BOOL;
  iActive : INT;  iWord : INT;
  p0 : BOOL; p1 : BOOL; p2 : BOOL; p3 : BOOL; p4 : BOOL;
  p5 : BOOL; p6 : BOOL; p7 : BOOL; p8 : BOOL; p9 : BOOL;
  p10 : BOOL;
  u0 : BOOL; u1 : BOOL; u2 : BOOL; u3 : BOOL; u4 : BOOL;
  u5 : BOOL; u6 : BOOL; u7 : BOOL; u8 : BOOL; u9 : BOOL;
  u10 : BOOL;
  iScan : INT;
  dRun1 : DINT;  dRun2 : DINT;
  tSensor : TON;  tDry : TON;  tWet : TON;  tHiHi : TON;  tLeak : TON;
  tOff1 : TON;  tOff2 : TON;  tNoFlow1 : TON;  tNoFlow2 : TON;
  trReset : R_TRIG;
END_VAR

(* 1. FIRST SCAN. The station always powers up in OFF. *)
IF NOT xInit THEN
  MODE_CMD := 0;  PUMP1_MAN := 0;  PUMP2_MAN := 0;  VALVE_CMD := 0;  ACK_CMD := 0;
  SP_LOW_ALM := 250;  SP_LAG_START := 350;  SP_LEAD_START := 500;
  SP_STOP := 800;  SP_HIGH_ALM := 900;
  CAL_MV_EMPTY := 1893;  CAL_MV_FULL := 3408;
  iLow := 250;  iLag := 350;  iLead := 500;  iStop := 800;  iHigh := 900;
  LEAD_PUMP := 1;
END_IF;

(* 2. OPERATOR REQUESTS *)
trReset(CLK := diReset);
xReset := trReset.Q;
xAck := xReset OR (ACK_CMD = 1);
ACK_CMD := 0;
IF (MODE_CMD < 0) OR (MODE_CMD > 2) THEN
  MODE_CMD := 0;
END_IF;
IF MODE_CMD <> 1 THEN
  PUMP1_MAN := 0;
  PUMP2_MAN := 0;
END_IF;

(* 3. LEVEL. 4-20 mA through a resistor. Below about 3.6 mA the wire or sensor has failed. *)
rMv := DINT_TO_REAL(aiTower) * 10000.0 / 65535.0;
LEVEL_MV := REAL_TO_INT(rMv);
xSignalBad := (rMv < 1700.0) OR (rMv > 9900.0) OR (CAL_MV_FULL < CAL_MV_EMPTY + 100);
tSensor(IN := xSignalBad, PT := T#1s);
IF CAL_MV_FULL >= CAL_MV_EMPTY + 100 THEN
  rLevel := (rMv - INT_TO_REAL(CAL_MV_EMPTY)) * 1000.0
            / (INT_TO_REAL(CAL_MV_FULL) - INT_TO_REAL(CAL_MV_EMPTY));
  rLevel := LIMIT(0.0, rLevel, 1200.0);
END_IF;
(* Hold the last good level while the signal is bad, and jump to the new one afterwards.
   Without this, a repaired sensor would look like an empty tank for a few seconds. *)
IF NOT xSignalBad THEN
  IF xInit AND NOT xSensorBad AND NOT xStuck THEN
    rFilt := rFilt + 0.05 * (rLevel - rFilt);
  ELSE
    rFilt := rLevel;
  END_IF;
END_IF;
xSensorBad := tSensor.Q;
LEVEL_PCT10 := REAL_TO_INT(rFilt);

(* 4. SETPOINTS. Accept a new set only if it is in a sensible order.
      Otherwise keep the last good set and raise an alarm. *)
xSpOk := (SP_LOW_ALM > 0) AND (SP_LOW_ALM < SP_LAG_START) AND (SP_LAG_START < SP_LEAD_START)
         AND (SP_LEAD_START < SP_STOP) AND (SP_STOP < SP_HIGH_ALM) AND (SP_HIGH_ALM < 1000);
IF xSpOk THEN
  iLow := SP_LOW_ALM;  iLag := SP_LAG_START;  iLead := SP_LEAD_START;
  iStop := SP_STOP;  iHigh := SP_HIGH_ALM;
END_IF;

(* 5. INTERLOCKS. Every switch is wired so that a broken wire looks like a trip. *)
IF NOT diEstopOk THEN
  xEstop := TRUE;
ELSIF xReset THEN
  xEstop := FALSE;          (* only the button at the station clears this *)
END_IF;
tLeak(IN := NOT diTrayDry, PT := T#500ms);
IF tLeak.Q THEN
  xLeak := TRUE;
ELSIF xReset AND diTrayDry THEN
  xLeak := FALSE;
END_IF;
tHiHi(IN := NOT diHighHighOk, PT := T#500ms);
xHiHi := tHiHi.Q;
tDry(IN := NOT diSourceOk, PT := T#1s);
tWet(IN := diSourceOk, PT := T#10s);
IF tDry.Q THEN
  xDry := TRUE;
ELSIF tWet.Q THEN
  xDry := FALSE;
END_IF;

(* 6. PUMP FAULTS. Running for 8 s with no flow. Uses the relays from the last scan. *)
IF xAck THEN
  xP1Fault := FALSE;
  xP2Fault := FALSE;
END_IF;
tNoFlow1(IN := doPump1 AND NOT diFlow1, PT := T#8s);
tNoFlow2(IN := doPump2 AND NOT diFlow2, PT := T#8s);
IF tNoFlow1.Q THEN
  xP1Fault := TRUE;
END_IF;
IF tNoFlow2.Q THEN
  xP2Fault := TRUE;
END_IF;

(* A frozen reading is the dangerous kind of sensor fault: the wire is fine and the number looks
   normal. Water is moving when a pump has flow or the valve is open, so within 20 s of that
   the level must have changed by 1 %. (The smoothing can add up to 10 s.) A longer wait is not safe: demand can empty the tower
   by about 40 % a minute. *)
IF xStuck AND xAck THEN
  xStuckAck := TRUE;
END_IF;
IF LEVEL_PCT10 >= 20 THEN
  xMoving := (doPump1 AND diFlow1) OR (doPump2 AND diFlow2) OR doValve;
ELSE                        (* near empty, only count when the level has to be rising *)
  xMoving := (doPump1 AND diFlow1 AND doPump2 AND diFlow2)
             OR (((doPump1 AND diFlow1) OR (doPump2 AND diFlow2)) AND NOT doValve);
END_IF;
IF xSignalBad OR ((LEVEL_PCT10 < 20) AND NOT xMoving) OR (rFilt > rStuckRef + 10.0) OR (rFilt < rStuckRef - 10.0) THEN
  rStuckRef := rFilt;
  iStuck := 0;
  IF NOT xSignalBad THEN
    xStuckMoved := TRUE;
  END_IF;
ELSIF xMoving THEN
  iStuck := iStuck + 1;
END_IF;
IF iStuck >= 200 THEN       (* 200 scans of 100 ms *)
  IF NOT xStuck THEN
    xStuckAck := FALSE;
  END_IF;
  xStuck := TRUE;
  xStuckMoved := FALSE;
  iStuck := 0;
END_IF;
(* Acknowledging is not enough: the reading must also have moved again. If the pumps are
   stopped and the valve is shut, move some water in Manual to prove the sensor works. *)
IF xStuck AND xStuckAck AND xStuckMoved THEN
  xStuck := FALSE;
END_IF;

(* 7. AUTO SEQUENCE. The lead pump alternates each cycle to share the wear. *)
IF (MODE_CMD = 2) AND NOT xSensorBad AND NOT xStuck THEN
  IF LEVEL_PCT10 <= iLead THEN
    xLeadReq := TRUE;
  END_IF;
  IF LEVEL_PCT10 <= iLag THEN
    xLagReq := TRUE;
  END_IF;
  IF LEVEL_PCT10 >= iStop THEN
    xLeadReq := FALSE;
    xLagReq := FALSE;
  END_IF;
ELSE
  xLeadReq := FALSE;
  xLagReq := FALSE;
END_IF;
IF xLeadWas AND NOT xLeadReq THEN
  LEAD_PUMP := 3 - LEAD_PUMP;
END_IF;
xLeadWas := xLeadReq;

IF MODE_CMD = 2 THEN
  IF LEAD_PUMP = 1 THEN
    xWant1 := xLeadReq OR (xLagReq AND xP2Fault);
    xWant2 := xLagReq OR (xLeadReq AND xP1Fault);
  ELSE
    xWant2 := xLeadReq OR (xLagReq AND xP1Fault);
    xWant1 := xLagReq OR (xLeadReq AND xP2Fault);
  END_IF;
ELSE
  xWant1 := (MODE_CMD = 1) AND (PUMP1_MAN = 1);
  xWant2 := (MODE_CMD = 1) AND (PUMP2_MAN = 1);
END_IF;

(* 8. OUTPUTS. A stopped pump rests 5 s before it may start again. *)
xPermit := (MODE_CMD <> 0) AND NOT xEstop AND NOT xLeak AND NOT xHiHi AND NOT xDry;
tOff1(IN := NOT doPump1, PT := T#5s);
tOff2(IN := NOT doPump2, PT := T#5s);
doPump1 := xWant1 AND xPermit AND NOT xP1Fault AND (doPump1 OR tOff1.Q);
doPump2 := xWant2 AND xPermit AND NOT xP2Fault AND (doPump2 OR tOff2.Q);
doValve := (VALVE_CMD = 1) AND (MODE_CMD <> 0) AND NOT xEstop AND NOT xLeak;

(* 9. ALARMS. Level alarms need 2 % of recovery to clear, so they do not chatter. *)
IF LEVEL_PCT10 <= iLow THEN
  xLowAlm := TRUE;
ELSIF LEVEL_PCT10 >= iLow + 20 THEN
  xLowAlm := FALSE;
END_IF;
IF LEVEL_PCT10 >= iHigh THEN
  xHighAlm := TRUE;
ELSIF LEVEL_PCT10 <= iHigh - 20 THEN
  xHighAlm := FALSE;
END_IF;
IF xSensorBad THEN          (* the level number means nothing now *)
  xLowAlm := FALSE;
  xHighAlm := FALSE;
END_IF;

IF xAck THEN
  u0 := FALSE; u1 := FALSE; u2 := FALSE; u3 := FALSE; u4 := FALSE;
  u5 := FALSE; u6 := FALSE; u7 := FALSE; u8 := FALSE; u9 := FALSE;
  u10 := FALSE;
END_IF;
IF xLowAlm AND NOT p0 THEN u0 := TRUE; END_IF;
IF xHighAlm AND NOT p1 THEN u1 := TRUE; END_IF;
IF xHiHi AND NOT p2 THEN u2 := TRUE; END_IF;
IF xDry AND NOT p3 THEN u3 := TRUE; END_IF;
IF xP1Fault AND NOT p4 THEN u4 := TRUE; END_IF;
IF xP2Fault AND NOT p5 THEN u5 := TRUE; END_IF;
IF xEstop AND NOT p6 THEN u6 := TRUE; END_IF;
IF xLeak AND NOT p7 THEN u7 := TRUE; END_IF;
IF xSensorBad AND NOT p8 THEN u8 := TRUE; END_IF;
IF NOT xSpOk AND NOT p9 THEN u9 := TRUE; END_IF;
IF xStuck AND NOT p10 THEN u10 := TRUE; END_IF;
p0 := xLowAlm; p1 := xHighAlm; p2 := xHiHi; p3 := xDry; p4 := xP1Fault;
p5 := xP2Fault; p6 := xEstop; p7 := xLeak; p8 := xSensorBad; p9 := NOT xSpOk;
p10 := xStuck;

iActive := 0;
IF p0 THEN iActive := iActive + 1; END_IF;
IF p1 THEN iActive := iActive + 2; END_IF;
IF p2 THEN iActive := iActive + 4; END_IF;
IF p3 THEN iActive := iActive + 8; END_IF;
IF p4 THEN iActive := iActive + 16; END_IF;
IF p5 THEN iActive := iActive + 32; END_IF;
IF p6 THEN iActive := iActive + 64; END_IF;
IF p7 THEN iActive := iActive + 128; END_IF;
IF p8 THEN iActive := iActive + 256; END_IF;
IF p9 THEN iActive := iActive + 512; END_IF;
IF p10 THEN iActive := iActive + 1024; END_IF;
ALARM_ACTIVE := iActive;
iWord := 0;
IF u0 THEN iWord := iWord + 1; END_IF;
IF u1 THEN iWord := iWord + 2; END_IF;
IF u2 THEN iWord := iWord + 4; END_IF;
IF u3 THEN iWord := iWord + 8; END_IF;
IF u4 THEN iWord := iWord + 16; END_IF;
IF u5 THEN iWord := iWord + 32; END_IF;
IF u6 THEN iWord := iWord + 64; END_IF;
IF u7 THEN iWord := iWord + 128; END_IF;
IF u8 THEN iWord := iWord + 256; END_IF;
IF u9 THEN iWord := iWord + 512; END_IF;
IF u10 THEN iWord := iWord + 1024; END_IF;
ALARM_UNACK := iWord;
doAlarm := (ALARM_ACTIVE > 0) OR (ALARM_UNACK > 0);

(* 10. STATUS FOR THE OPERATOR SCREEN *)
IF doPump1 AND NOT xP1Was AND (PUMP1_STARTS < 32767) THEN
  PUMP1_STARTS := PUMP1_STARTS + 1;
END_IF;
IF doPump2 AND NOT xP2Was AND (PUMP2_STARTS < 32767) THEN
  PUMP2_STARTS := PUMP2_STARTS + 1;
END_IF;
xP1Was := doPump1;
xP2Was := doPump2;

iScan := iScan + 1;
IF iScan >= 10 THEN         (* 10 scans of 100 ms = 1 s *)
  iScan := 0;
  HEARTBEAT := HEARTBEAT + 1;
  IF HEARTBEAT > 9999 THEN
    HEARTBEAT := 0;
  END_IF;
  IF doPump1 AND (PUMP1_RUN_MIN < 32767) THEN
    dRun1 := dRun1 + 1;
    PUMP1_RUN_MIN := DINT_TO_INT(dRun1 / 60);
  END_IF;
  IF doPump2 AND (PUMP2_RUN_MIN < 32767) THEN
    dRun2 := dRun2 + 1;
    PUMP2_RUN_MIN := DINT_TO_INT(dRun2 / 60);
  END_IF;
END_IF;

PUMP1_STATE := 0;
IF xP1Fault THEN
  PUMP1_STATE := 2;
ELSIF doPump1 THEN
  PUMP1_STATE := 1;
END_IF;
PUMP2_STATE := 0;
IF xP2Fault THEN
  PUMP2_STATE := 2;
ELSIF doPump2 THEN
  PUMP2_STATE := 1;
END_IF;
VALVE_STATE := 0;
IF doValve THEN
  VALVE_STATE := 1;
END_IF;
MODE_STATE := MODE_CMD;

iWord := 0;
IF diSourceOk THEN iWord := iWord + 1; END_IF;
IF diHighHighOk THEN iWord := iWord + 2; END_IF;
IF diEstopOk THEN iWord := iWord + 4; END_IF;
IF diFlow1 THEN iWord := iWord + 8; END_IF;
IF diFlow2 THEN iWord := iWord + 16; END_IF;
IF diTrayDry THEN iWord := iWord + 32; END_IF;
IF diReset THEN iWord := iWord + 64; END_IF;
INPUT_WORD := iWord;
iWord := 0;
IF doPump1 THEN iWord := iWord + 1; END_IF;
IF doPump2 THEN iWord := iWord + 2; END_IF;
IF doValve THEN iWord := iWord + 4; END_IF;
IF doAlarm THEN iWord := iWord + 8; END_IF;
OUTPUT_WORD := iWord;
xInit := TRUE;
END_PROGRAM
