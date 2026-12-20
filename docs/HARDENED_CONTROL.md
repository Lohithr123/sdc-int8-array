# Week 6: a hardened sequencer for the control-logic escapes

Every checksum in weeks 1 to 5 missed faults in the sequencer (`cnt`, `busy`, `done`). A corrupted counter changes
*which* products are computed or when the result is declared ready, and the checker, driven by the same counter,
checks the wrong thing consistently. No weighting can fix that, so the fix has to be in the control logic.

## Design (`HC=1`)

A second copy of the sequencer (`cnt2`, `busy2`, `done2`) runs the same equations on its own state, from the same
`start` input. Every cycle the two copies are compared. Any difference sets a sticky flag `cerr` and immediately forces
`done_o` and `alarm_o` high: the run stops with an alarm (fail-stop) instead of finishing late, never finishing, or
finishing with a silently wrong result. The datapath and the ABFT checker are unchanged and still use the first copy.

A fault in the second copy or in `cerr` raises an alarm on a correct result (a false alarm). That is the price of
detection without voting; a third copy with majority voting would correct instead, at roughly twice the cost.

New fault sites: the second copy and the flag, `CW + 3` bits (7 at N=4, K=4), all in the CTL class.
`HC=0` (default) leaves the design exactly as before.

## Results

All numbers from runs in this repository on 20 Dec 2026.

**Formal (`results/formal/hctl.jsonl`).** Bounded proofs over the whole run, operands symbolic, every control bit, flips
at any cycle, flips in the check cycle, stuck-at 0 and 1, and liveness (`done` always comes):

| | Jobs | PASS | FAIL |
|---|---|---|---|
| `HC=1`, N = 2, 3, 4 (K = 2, 2, 4), no checker and scalar checker | 30 | 30 | 0 |
| `HC=0`, N=4, K=4, no checker and scalar checker (baseline) | 10 | 4 | 6 |

The six baseline failures are counter faults; the four safety ones replay as silent corruption in both the Python model
and the RTL, the two liveness ones are hangs. With `HC=1` the longest job took 4.8 s. The N=4 runs use 2-bit operands,
but the control logic depends only on N and K (the counter runs to T = K + 2N - 2), so it is exactly the control logic
of the N=4, K=4 INT8 tile.

**Fault campaigns (N=4, K=4, DW=8, AW=32, 400 uniform and 400 real operand sets, every control bit at every cycle up to
the check cycle, plus stuck-at 0 and 1).** Control-fault outcomes:

| Checker | Without hardening: silent / hang | With `HC=1`: silent / hang | With `HC=1`: false alarms |
|---|---|---|---|
| scalar, equal weights | 8,025 / 28,800 of 62,400 | 0 / 0 of 135,200 | 29,722 |
| dual radix, WM=4 | 7,998 / 28,800 of 62,400 | 0 / 0 of 135,200 | 29,716 |
| row + column | 8,024 / 28,800 of 62,400 | 0 / 0 of 135,200 | 29,020 |

Six campaign files, 28,683,200 simulations in all. The other fault classes are unaffected in kind: with `HC=1` the dual
and row+column checkers still had no silent case from accumulator (compute window), activation, weight or checker
faults, and the equal-weight scalar checker still misses some operand-register faults at rates like week 1's (each file
has its own operand samples, so the rates differ a little).

**Tests.** With `HC=1`, every single control fault (flip at any cycle up to the check cycle, stuck-at 0 or 1) ends
benign, detected or as a false alarm, for no checker, the scalar, the dual and the row+column checker; without it some
are silent or hang. 107 tests pass in all.

**Cost.** About 16 to 42 generic cells at N=4 depending on the checker (17,798 to 17,828 cells without a checker), under
0.3 %. That is smaller than the run-to-run noise of these counts, so the exact figure is uncertain; the added logic is
one counter, two flags, a comparator and the sticky flag.

## What this gives the paper

Together with week 3: with a radix or dual checker (or full row+column) and `HC=1`, every single fault in the
activation, weight, accumulator (compute window), checker and control registers is either harmless, detected, or a
false alarm. Two gaps remain:

- **Accumulator flips after the check** (in the cycle where the check is made, before the result is read) are silent
  for every checker. Closing them needs either the check moved to the read-out or parity on the accumulators
  between check and read-out.
- **False alarms** from faults in the second copy, about 22 % of control-fault injections. They cost a recompute, not
  a wrong answer.

## Limits

- One fault per run; faults in the comparison logic itself are not modelled (only register bits are fault sites).
- The formal runs are at small operand widths; they cover the INT8 tile's control logic exactly, but its datapath only
  through the argument above.
- The fail-stop output means a control fault always costs a recompute; it never silently passes.
