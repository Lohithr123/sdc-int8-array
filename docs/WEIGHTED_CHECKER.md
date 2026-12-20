# Weighted scalar checkers (week 2)

The scalar ABFT check compares one number, `sum_ij u_i v_j C_ij`, with `(u'A)(Wv)`. Week 1 showed that with equal or odd weights it misses some single faults in the activation and weight pipeline registers once N >= 3. This note adds three weightings of the same scalar check, gives the argument for which faults each one can and cannot miss, and records what was run to test it.

Nothing here has been reviewed outside the repository.

## Why the scalar check misses pipeline-register faults

A flip in the activation register `a_r[i][j]` corrupts one operand value by `e = ±2^b` (b < DW). The corrupted value moves right along row i, so each PE `(i, j')` with `j' > j` multiplies it once, by whatever weight `x_j'` reaches that PE in that cycle. The accumulator errors are `E_j' = e * x_j'`, and the scalar check sees

    Delta = u_i * e * sum_{j'>j} v_j' * x_j'.

With equal weights this is zero whenever the weights in the row suffix sum to zero (for example 3 and -3). Odd weights cancel too: with `v_1 = 3` and `v_2 = 5`, weights 5 and -3 give `3*5 + 5*(-3) = 0`. A weight-register fault does the same down a column, with `u` in place of `v`.

## The three new weightings

All three set `u_i = 2^(RB*i)` and `v_j = 2^(RB*j)` and widen the checker from AW to `CKW = AW + 2*RB*(N-1)` bits, so that no weighted error is lost modulo 2^CKW.

| WM | RB | CKW at N=4, K=4, DW=8, AW=32 | What it is |
|---|---|---|---|
| 2 | 1 | 38 | Powers of two, the positional form of the doubling checksum proposed (in simulation) by the light-abft-systolic-array repository |
| 3 | DW | 80 | Radix just above one operand |
| 4 | DW + clog2(K) | 92 | Radix just above the sum of K operands |

All three need the condition the design already states: no accumulator overflows AW in a fault-free run (AW >= 2*DW + clog2(K) + 1).

## Argument

For an operand-register fault the weighted error has the form

    Delta = u_i * 2^b * R^(j+1) * sum_m R^m y_m,      R = 2^RB,

where the digits `y_m` are what the corrupted operand was multiplied by in each downstream PE (up to sign). Two facts carry the argument.

1. If every digit satisfies `|y_m| < R` and not all are zero, the sum is not zero: the lowest nonzero digit would have to be a multiple of R.
2. The check works modulo 2^CKW, so a nonzero `Delta` could still vanish if it had at least CKW factors of two. If every `y_m` has fewer than RB factors of two, the sum has `RB*m0 + (factors of two in y_m0)` of them, where m0 is the lowest nonzero digit. Adding those of `u_i`, `2^b` and `R^(j+1)` gives fewer than CKW whenever AW >= 2*DW - 1 + clog2(K), which the overflow condition implies.

**Single-cycle flip in an activation or weight register, WM=3.** Here `y_m = x_m`, a weight, so `|y_m| <= 2^(DW-1) < 2^DW = R`. Both facts hold, so the check fires whenever any accumulator is wrong. This holds for every N, K, DW and AW that meet the overflow condition.

**Single fault in one accumulator, any of WM 2-4.** Only one PE is wrong, by some `d` that is not zero modulo 2^AW. Then `Delta = R^(i+j) * d`, which has fewer than CKW factors of two. Equal weights already catch these, as week 1 found.

**Stuck-at in an activation or weight register.** The stuck bit can corrupt the operand in every one of the K products a PE makes, always in the same direction, so `y_m = sum_k d_k x_km` with each d_k in {0, 1}, and `|y_m|` can reach `K * 2^(DW-1)`. That is larger than `2^DW`, so WM=3 can cancel. A concrete case (DW=8, K=4, N=3): bit 0 of `a_r[0][0]` stuck at 0, row 0 of A all odd, column 1 of W all -128, column 2 of W summing to 2. The errors are +512 and -2, and `512*256 - 2*256^2 = 0`. WM=4 picks `R = 2^(DW + clog2 K)`, which is larger than `K * 2^(DW-1)`, so both facts hold again and the check fires.

**WM=2.** With `R = 2`, digits can exceed R, and weights 2 and -1 give `2*2 - 1*4 = 0`. Powers of two do not close the gap.

**What no weighting can fix.** A flip of an accumulator after the check cycle, and faults in the control logic (counter, `busy`, `done`), are outside what any checksum sees. They remain escapes by construction.

Derived on paper but not run: one bit less than these radices cancels (weights `-2^(DW-1)` and 1 for WM=3; the stuck-at pattern above for WM=4 when K is a power of two), so both values of RB are the smallest that work.

## What was run

All numbers below were printed by runs in this repository on 18 Dec 2026. Raw data: `results/formal/weighted.jsonl`,
`results/campaign/tile_*_CHK1_WM[234]_*.npz`, `results/summary/tile_summary.csv`, `results/summary/gate_counts_n4.txt`.

**Tests.** The Python model and the RTL agree, fault by fault, for WM 2-4 (exhaustively over every site, mode and cycle at
N=3, K=2, DW=2, AW=5, and on 4,000 random faults each at N=4, K=4, DW=8, AW=32). No false alarm in fault-free runs, extreme
operands included, up to N=8. Hand-built cases: weights (2, -1) defeat WM=2 for every bit of the flipped register and are
caught by WM=3; the stuck-at pattern above is silent under WM=3 and caught by WM=4.

**Bounded formal runs, (N, K, DW, AW) = (3, 2, 2, 5)**, 75 jobs: 36 PASS, 22 FAIL, 17 TIMEOUT. All 19 safety FAILs were
replayed and give silent corruption in both the Python model and the RTL.

| Register class, fault | WM=2 | WM=3 | WM=4 |
|---|---|---|---|
| ACT or WGT, single-cycle flip | FAIL | TIMEOUT (300 s) | TIMEOUT (300 s) |
| ACT or WGT, stuck-at 0 or 1 | FAIL | FAIL | TIMEOUT (300 s) |
| ACC, flip or stuck-at in the compute window | TIMEOUT (60 s) | TIMEOUT (60 s) | TIMEOUT (60 s) |
| ACC, flip in the check cycle | FAIL | FAIL | FAIL |
| CHK (checker state), any | PASS | PASS | PASS |
| CTL, counter flip or stuck-at 1 | FAIL | FAIL | FAIL |

So the solver finds the predicted escapes in seconds: WM=2 for single flips, and WM=3 for stuck-at faults already at K=2
(one counterexample: row 0 of A = (1, -1), column 1 of W = (-2, -2), column 2 = (1, 0), bit 0 of `a_r[0][0]` stuck at 0;
errors +4 and -1, and `4*4 - 1*16 = 0`). It does **not** prove the closures: every job where the argument predicts PASS
timed out. The formal evidence for WM=3 and WM=4 is therefore one-sided.

**Fault campaigns, 8-bit operands, 32-bit accumulators, K=4**, 400 uniform random operand pairs and 400 tiles from the
digits MLP (100 of each at N=8), every register bit at every cycle plus stuck-at 0 and 1; 14 files, 62,486,400 simulations:

| | N=3, WM=3 | N=3, WM=4 | N=4, WM=2 | N=4, WM=3 | N=4, WM=4 | N=8, WM=3 | N=8, WM=4 |
|---|---|---|---|---|---|---|---|
| Silent share, ACT flips, uniform / real | 0 / 0 | 0 / 0 | 0.00050 / 0.00163 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Silent share, WGT flips, uniform / real | 0 / 0 | 0 / 0 | 0.00050 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| ACT or WGT stuck-at with any silent case | none | none | yes | none | none | none | none |

For comparison, equal weights gave 0.00031 / 0.00144 (ACT) and 0.00050 / 0 (WGT) at N=4, and silent cases in up to 320 of
512 ACT or WGT bits at N=8; WM=3 and WM=4 gave none of 512. Accumulator and checker-state
faults in the compute window were never silent; accumulator flips in the check cycle were always silent; control faults
were silent in 13-15 % of compute-window flips, as before. N=8 used 100 operand pairs per data set, so a rare case can be missed there. Random data never produced the WM=3 stuck-at escape: it needs
the structured operands of the hand-built case and the formal counterexample.

**Cost** (week 4; generic yosys cells after `synth -flatten`, K=4, DW=8, AW=32, injection hooks stripped;
`results/summary/gate_counts_n4.txt`, `gate_counts_n8.txt`). The RTL now has a parameter `OPT`. `OPT=1`, the default,
sizes every checker's arithmetic to the widths its values need, and sums only the buffer column of the current step.
`OPT=0` is the week-2 version, kept for comparison. Both compute the same values, and all tests pass on `OPT=1`.

| Checker | N=4, OPT=0 | N=4, OPT=1 | N=8, OPT=1 |
|---|---|---|---|
| none | 17,343 | 17,343 | 69,590 |
| scalar, equal weights | +32.6 % | +24.6 % | +18.0 % |
| scalar, odd weights | +75.0 % | +57.6 % | not run |
| scalar, WM=2 | +36.7 % | +29.0 % | not run |
| scalar, WM=3 | +101.4 % | +74.4 % | +66.3 % |
| scalar, WM=4 | +124.3 % | +90.9 % | +84.4 % |
| row + column | +81.8 % | +77.8 % | +53.9 % |

Sizing cut the radix checkers by about a quarter, but they still cost about as much as the full row+column checker at
N=4, and more at N=8. The reason is structural, not a matter of tuning: with radix weights the predictor
`(sum_i R^i a_ik)(sum_j R^j w_kj)` packs a whole row of A and a whole column of W into one number each, so its one
multiplier (33 x 33 bits at N=4, 65 x 65 at N=8) does about as much work as all N^2 PE multipliers together. Its cost
grows with N^2, while the row+column checker's grows with N. The row+column checker also catches every single
activation or weight register fault: the error of an activation fault lies in one row, so each column holds at most one
wrong entry and its column check sees it (and the same for weight faults and row checks). That argument is not
machine-checked here, but the campaigns found no silent case for it (`docs/STATUS.md`).

So for this tile the radix scalar check closes the blind spot, but not more cheaply than full ABFT.

**Week 5: the dual radix check (`CHK=3`).** Two scalar checks instead of one: `sum_ij 2^(RB*j) C_ij`, weighted along
columns, and `sum_ij 2^(RB*i) C_ij`, weighted along rows, with predictors `(sum_i a_ik)(sum_j 2^(RB*j) w_kj)` and
`(sum_i 2^(RB*i) a_ik)(sum_j w_kj)`. An activation fault's errors lie in one row, so the column-weighted check is the
one-directional radix sum of week 2 and cannot cancel; a weight fault is caught by the other check in the same way.
Each predictor is only AW + RB*(N-1) bits (56 at N=4 with WM=3) and each multiplier about 10 x 33 bits.
WM=3 gives single flips and WM=4 stuck-at faults as before; the radix lemma for this check is in `docs/FORMAL_PROOF.md`.

| Checker (OPT=1) | N=4 | N=8 |
|---|---|---|
| scalar, equal weights (leaves the gap) | +22.9 % | +18.0 % |
| scalar radix, WM=3 / WM=4 | +73.4 % / +89.6 % | +66.3 % / +84.4 % |
| dual radix, WM=3 / WM=4 | +70.6 % / +75.4 % | +51.7 % / +55.4 % |
| row + column | +75.1 % | +53.9 % |

(`results/summary/gate_counts_n4_chk3.txt`, `gate_counts_n8_chk3.txt`; the N=8 row+column and scalar figures are from
the week-4 run, whose no-checker count differed by 1.4 %.)

The dual check grows with N, not N^2, so it beats the single radix check clearly at N=8. But it costs the same as full
row+column ABFT within the few per cent of noise in these counts. The reason: any of these checks has to add the
accumulators along rows and along columns (or along anti-diagonals) at the check cycle, and those adder trees, shared
in kind by all of them, dominate once the predictor multipliers are small. What the dual check saves is state: 2 x 56 (WM=3)
predictor bits at N=4 instead of row+column's 8 x 32, and 2 x 88 instead of 16 x 32 at N=8, which also means fewer
checker fault sites. It gives no error location, which row+column does.

Campaign (N=4, 400 uniform and 400 real operand sets, every bit at every cycle plus stuck-at): no silent case from
accumulator, activation, weight or checker-state faults in the compute window for either WM; control faults silent in
14-15 % of compute-window flips and accumulator flips in the check cycle always silent, as for every other checker.

The cell counts for the same no-checker logic moved between 17,315 and 17,803 across RTL versions and runs, so
differences of a few per cent are noise of this generic flow.

## Limits

- The argument covers one fault per run in the compute window. It does not cover two faults.
- It assumes the input buffers are protected (as in `docs/THREAT_MODEL.md`) and that the checker's own operand sums are computed from them.
- The formal runs are bounded and use 2-bit operands. The argument is what covers 8-bit operands; the simulations at 8 bits test it but do not prove it.
- The cost figures are generic yosys cell counts, not an area or timing result in a real library.
- Weighted checksums are an old idea in the ABFT literature. The contribution to check is the RTL-level argument, the counterexamples, and the cost comparison, not the weighting itself. `docs/PRIOR_ART.md` should be updated once the weighted-checksum papers are read.
