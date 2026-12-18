# Fault model and outcome classes

Everything here is the contract between the RTL (`rtl/sdc_tile.v`), the Python twin (`sdcbench/model.py`),
the simulation harness (`sim/harness.cpp`) and the formal wrapper (`formal/sdc_tile_fv.v`).

## Design under test
`sdc_tile`: N x N output-stationary systolic tile, C = A (N x K) * W (K x N), signed DW-bit operands,
signed AW-bit wrapping accumulators (AW >= 2*DW). One tile execution takes T = K + 2N - 2 compute cycles
(c = 0..T-1), one check cycle (c = T), and `done` is visible at c = T+1.

Checker (`CHK`):
- 0: none
- 1: "light" ABFT: one scalar check, sum_ij u_i v_j C_ij == (u'A)(W v)
- 2: full row + column checks (Huang-Abraham style): per-row and per-column weighted sums
- `WM`: checksum weights all ones (0) or odd weights u_i = 2i+1, v_j = 2j+1 (1)

The operand buffers `a_buf`/`w_buf` are **assumed ECC-protected and are not fault sites.**
The checker's predictors are computed from those buffers, not from the array.

## Fault sites (one state bit per fault)
| class | registers | number of bits |
|---|---|---|
| ACC | accumulators `acc[i][j]` | N*N*AW |
| ACT | activation pipeline registers `a_r[i][j]` | N*N*DW |
| WGT | weight pipeline registers `w_r[i][j]` | N*N*DW |
| CTL | `cnt`, `busy`, `done` | CW + 2 |
| CHK | predictor registers and `alarm_r` | 0 / AW+1 / 2*N*AW+1 |

The index layout is in `rtl/sdc_layout.vh` and mirrored in `sdcbench/config.py`; a test pins the two together.

## Fault modes
- flip: the chosen bit is inverted in the next-state value at the clock edge that ends compute cycle `c` (transient, single event upset)
- sa0 / sa1: the bit is forced to 0 / 1 on every edge from c = 0 until the consumer samples (permanent)

Single fault only. Multiple simultaneous faults, faults in the operand buffers, in the input/output ports,
timing faults and faults in the checker's combinational logic are out of scope (see docs/STATUS.md).

## Consumer and outcome classes
The consumer samples `(C, alarm)` at the first cycle c <= WD = T+4 where `done` is high. If `done` is never seen by WD that is a **HANG**.
Compared with the fault-free result `A*W (mod 2^AW)`:

| outcome | C correct? | alarm |
|---|---|---|
| BENIGN | yes | no |
| FALSE_ALARM | yes | yes |
| DETECTED | no | yes |
| **SDC** | **no** | **no** |
| HANG (detected-unrecoverable, DUE) | n/a | n/a |

On an alarm the system is assumed to re-execute (transient) or retire the array (permanent); this repository measures the alarm, not the recovery.

## Windows
Flips are applied at every c in 0..T. c < T is the *compute window*; c = T is the *check-cycle window*
(the edge after the check has already been evaluated), which a one-shot check cannot cover by construction.
Results are always reported separately for the two.

## Formal statements (formal/sdc_tile_fv.v)
PROP 0 (safety): for all A, W, fault site in the class, fault cycle in the window: not SDC.
PROP 1 (liveness): for all of the same: `done` is seen by c = WD.
A PASS is an UNSAT result of a bounded model check over the whole run window for the stated sizes only. It says nothing about other N, K, DW, AW.
