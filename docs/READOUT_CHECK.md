# Week 7: the read-out check, and the full design

## The last escape

Every checker so far compares once, in the check cycle (c = T), and the result is read one cycle later. An accumulator
bit flipped at the end of the check cycle changes the result after it was checked, so it was silent for every checker
(100 % of such flips in every campaign).

## The fix (`RC=1`)

The checker comparison is already computed every cycle from the current accumulators and predictors. With `RC=1` it
also drives `alarm_o` once `done` is set:

    alarm_o = alarm_r | (done & mismatch) | (sequencer error, HC=1)

So the alarm describes the accumulators as they are read, not as they were one cycle earlier. No new state, no new
fault sites; the logic is one AND and one OR. A fault in a predictor register in the check cycle now raises an alarm
on a correct result (a false alarm) instead of being ignored.

## Results

All numbers from runs in this repository on 20 Dec 2026.

**Formal (`results/formal/rc.jsonl`).** Accumulator and checker-register flips in the check cycle, operands symbolic,
N = 2 and 3, scalar and row+column checkers: with `RC=1` 8 of 8 jobs PASS; without it the 4 accumulator jobs FAIL and
their counterexamples replay as silent corruption in both the Python model and the RTL.

**The full design, fault campaigns** (N=4, K=4, DW=8, AW=32, 400 uniform and 400 real operand sets, every register
bit of every class, flips at every cycle up to and including the check cycle, stuck-at 0 and 1):

| Design | Simulations | Silent | Hang | False alarms |
|---|---|---|---|---|
| dual radix (WM=4) + hardened sequencer + read-out check | 9,422,400 | 0 | 0 | 1,288,834 |
| row + column + hardened sequencer + read-out check | 10,795,200 | 0 | 0 | 2,605,560 |
| scalar, equal weights + hardened sequencer + read-out check | 8,465,600 | 2,074 | 0 | 354,093 |
| dual radix (WM=4) + hardened sequencer, no read-out check | 9,422,400 | 409,600 | 0 | 1,190,242 |

The scalar check's 2,074 silent cases are all activation and weight register faults: its blind spot from week 1,
which the other two checkers close. The 409,600 without the read-out check are all accumulator flips in the check cycle.

Every bit is injected at every cycle in each campaign, so the false-alarm counts compare directly: the dual radix
design raises about half as many false alarms as row+column, because its checker holds 2 x 62 predictor bits against
row+column's 8 x 32. That is the one measurable advantage of the dual check found so far.

**Tests.** `test_full_design_has_no_silent_or_hung_outcome_for_any_single_register_fault` runs the same sweep on 20
operand sets for both full designs; `test_readout_check_catches_accumulator_flips_after_the_check` checks the fix for
three checkers. 120 tests pass in all.

**Cost.** None measurable: with the hardened sequencer, the full designs are 30,448 (dual) and 30,855 (row+column)
cells against 30,457 and 30,883 without the read-out check, differences inside the noise of the counts
(`results/summary/gate_counts_n4_full.txt`).

## Where this leaves the claim

For the 4x4 INT8 tile with the dual radix (WM=4) or row+column checker, the hardened sequencer and the read-out check,
no single register-bit fault in any class, transient or stuck, gave a silent or hung result in 20 million simulations.
For activation and weight registers this is also proved at full width (week 3, assuming fault-free checker
correctness); for control registers it is proved at the INT8 tile's control logic (week 6); for the check-cycle
accumulator flip it is proved at small widths here and follows at full width from the single-error case of the radix
argument (`docs/WEIGHTED_CHECKER.md`).

Not covered: faults in combinational logic (only register bits are fault sites), faults in the input buffers (assumed
ECC-protected, `docs/THREAT_MODEL.md`), more than one fault per run, and faults after the result has been read.
