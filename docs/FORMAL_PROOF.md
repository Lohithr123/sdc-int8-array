# Week 3: proof at full width that the radix checkers catch operand-register faults

`docs/WEIGHTED_CHECKER.md` gave a pen-and-paper argument that the radix-weighted scalar checks (WM=3 and WM=4) catch every
single fault in the activation and weight pipeline registers. The week-2 bounded formal runs found every predicted escape
but timed out on every case the argument says is caught. This note splits the argument into steps, checks the two
substantial steps by machine at full width (8-bit operands, 32-bit accumulators), and says which steps rest on reading the
RTL or on assumptions.

## The claim

For the tile with N=4, K=4, DW=8, AW=32 and the scalar check with radix weights:

- WM=3: every single bit-flip in an activation register `a_r[i][j]` or weight register `w_r[i][j]`, at any compute cycle,
  that changes the output raises the alarm;
- WM=4: the same, and also every stuck-at-0 or stuck-at-1 bit in one of those registers held for the whole run;
- neither kind of fault delays `done`.

Under three assumptions:

- **A1** one fault per run, in one of those registers;
- **A2** no accumulator overflows in a fault-free run: AW >= 2*DW + clog2(K) + 1 (here 32 >= 19);
- **A3** a fault-free run raises no alarm. This is the checker's functional correctness, the textbook ABFT identity. It is
  tested (no false alarm in any test or campaign, extreme operands included) but **not proved** here at full width.

## The steps

**E. Error form (machine-checked, `formal/run_errform.py`, wrapper `formal/sdc_errform_fv.v`).** For a fault in `a_r[i][j]`,
the faulty tile's output equals the matrix product with the corrupted activation values substituted in exactly the
processing elements (i, j') with j' > j; the rest of the output is unchanged, and `done` rises on time. For a flip at
cycle c, one value changes, `A[i][k0]` with k0 = c - i - j; for a stuck bit, every `A[i][k]` has that bit forced. Weight
registers give the same down a column. Operands are symbolic; each query covers one register, all its bits and (for flips)
all compute cycles at once.

To make this tractable the PE multiplier, now its own module `sdc_mul`, is replaced in the proof by an arbitrary function
f with f(x, 0) = f(0, y) = 0. The lemma is proved for every such f, so it holds for signed multiplication, which is one of
them. Without this step the first single-bit queries had not finished after 5 minutes; with it a whole register takes about a minute. A negative control (a deliberately
wrong expectation, the flip landing one operand later) must and does produce counterexamples, and at small widths
(N=3, K=2, DW=2, AW=5) it produces exactly the same 68 counterexample faults with the real multiplier and with the
abstract one.

**S. Linear check sum (from the RTL text, lines 210-257 of `rtl/sdc_tile.v`; with `OPT=1` it adds the anti-diagonals first,
which gives the same value).** The checker compares
`s(C) = sum_ij u_i v_j sext(C_ij) mod 2^CKW` with the predictor `p`, which is computed only from the input buffers and so is
the same in the faulty and the fault-free run. Under A2 neither the faulty nor the fault-free accumulators wrap, so
`s(C_faulty) - s(C_ok) = sum u_i v_j Delta_ij mod 2^CKW`, with `Delta = C_faulty - C_ok` as exact integers. From E,
`Delta_{i,j'} = e * W[k0][j']` for a flip and `sum_k e_k * W[k][j']` for a stuck bit.

**R. Radix lemma (machine-checked, `formal/lemma_radix.py`).** For every register position, bit and suffix, no operands
give some `Delta != 0` with `sum u_i v_j Delta_ij = 0 mod 2^CKW`. Checked exactly at DW=8, AW=32 for N = 2, 3, 4, 8 and
K = 4, 8, 16. Controls: the same queries for WM=2 with flips and for WM=3 with stuck-at bits must find a cancellation, and do.

**Conclusion.** Under A3, `p = s(C_ok)`. So `alarm = (s(C_faulty) != p) = (s(C_faulty) != s(C_ok))`, which by S and R is
true whenever `C_faulty != C_ok`.

## What was run

Raw data: `results/formal/errform.jsonl`, `results/formal/lemma_radix.jsonl`. Solver: Bitwuzla through its Python API;
models written by yosys. All runs on 20 Dec 2026, 2 cores.

**Error form (E), N=4, K=4, DW=8, AW=32, WM=3 build.** 96 queries: 32 registers (16 activation, 16 weight) x three fault
modes (flip at any compute cycle, stuck-at 0, stuck-at 1), each covering every bit of its register. All 96 proved
(UNSAT), median 55 s, longest 77 s, 89 minutes of solver time in all. Negative control on 8 activation registers: 6
counterexamples; the 2 without one are `a_r[0][3]` and `a_r[1][3]`, last-column registers whose values no PE consumes.
At small widths (N=3, K=2, DW=2, AW=5) the per-bit version proved all 288 faults, with the real multiplier and with the
abstract one.

**Radix lemma (R), DW=8, AW=32.** 1,040 claim queries, all proved: WM=3 single flips for N = 2, 3, 4, 8 (104), and WM=4
flips, stuck-at 0 and stuck-at 1 for N = 2, 3, 4, 8 and K = 4, 8, 16 (936). Longest 88 s (N=8, K=16, stuck-at 0).
Controls: all 216 control queries at N >= 3 found a cancellation (WM=2 with flips, WM=3 with stuck-at bits); at N=2 none
can exist (a single PE downstream), and none was found. Only the last register row is queried; the script's header gives
the one-line reason this covers every row.

## The dual radix check (week 5)

Step E does not involve the checker, so it holds unchanged for `CHK=3`. Step S holds in the same way: each of its two
check sums is linear in the accumulators (RTL lines with `s3c` and `s3r`). For step R, `formal/lemma_radix.py --dual`
asks for operands that make both checks miss at once, with each check reduced modulo its own width AW + RB*(N-1).
1,040 claim queries (WM=3 flips for N = 2, 3, 4, 8; WM=4 flips and stuck-at for N = 2, 3, 4, 8 and K = 4, 8, 16), all
proved; longest 73 s (`results/formal/lemma_radix_dual.jsonl`). Controls: all 144 at N >= 4 found a joint
cancellation (WM=2 flips, WM=3 stuck-at); at N <= 3 none exists, since two downstream errors cannot cancel in both
checks, and none was found. So under the same assumptions A1 to A3 (A3 now for the dual checker), WM=3 and WM=4 give the
same guarantees with `CHK=3`.

## Limits

- A3 is assumed. Proving the ABFT identity through the RTL at full width is a different problem (sums of products against
  products of sums); the monolithic proofs of week 1 already timed out on it at 4-bit operands. An algebraic method would
  be the next thing to try.
- Step S is read off the RTL, not machine-checked.
- E was proved for the N=4 tile only. At N=8 each query would cover 64 PEs; that run has not been tried.
- E was run on the WM=3 build. The output path does not depend on WM (the checker is not in the fan-in of `c_flat`), so it
  carries over to WM=4, but that build was not run separately.
- Accumulator faults, checker-state faults, control faults and faults in the check cycle are not covered by this proof.
  Week 2 already showed control faults and check-cycle accumulator flips escape every checksum.
- Moving the PE multiply into `sdc_mul` changes no logic: all 70 tests and the 50-job formal smoke suite give the same
  results as before, and yosys cell counts moved by under 2 % (17,315 to 17,529 cells without a checker), which is the
  flow's own noise seen in week 2. `results/summary/gate_counts_n4.txt` still holds the week-2 counts.
- The solver is trusted. Bitwuzla is a mature bit-vector solver, but no independent proof certificate was produced.
