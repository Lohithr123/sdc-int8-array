# Status

State of the scaffold on 18 Dec 2026. Every number here was printed by a run in this repository; the raw data
are under `results/`. Nothing has been reviewed by anyone outside the repository, and nothing has been published.

## What ran

| Item | Result |
|---|---|
| Unit and property tests (`make test`) | 122 passed (44 from week 1, 26 weighted checkers, 19 dual radix checker, 18 hardened sequencer, 13 read-out check, 2 CNN campaign) |
| Python model against Verilator RTL, random faults | 17,500 faults over 7 configurations, 0 mismatches |
| Tile campaign (week 1) | 16 result files, 384,964 fault points, 69,515,200 simulations (`results/manifest.json`) |
| Application campaign | 4,000 transient flips and 400 permanent stuck-ats for each of three checker variants, on a 64-32-10 INT8 MLP (digits, 360 test images) |
| Bounded formal runs (`results/formal/results.jsonl`, an append-only log: the last entry per job counts; five early liveness jobs logged ERROR before a fix and were rerun) | 195 distinct jobs: N=2: 91 PASS, 29 FAIL; N=3: 45 PASS, 24 FAIL, 6 TIMEOUT |
| Exhaustive cross-check, N=2, K=2, DW=2, AW=4 (all 2^16 operand pairs) | 120 cells compared with the formal verdicts: 91 PASS and 29 FAIL, 0 disagreements |
| Counterexample replay | 45 safety FAILs replayed as SDC in both the Python model and the RTL; 8 FAIL entries carry no replay record |
| Week 8: INT8 CNN on Fashion-MNIST (`docs/CNN_CAMPAIGN.md`) | INT8 test accuracy 88.56 % (float 88.55 %). 200,000 transient and 80 stuck-at faults per design, seven designs: silent label changes per transient fault 2.75 % with no checker, 0.15-0.18 % with any checker alone, none (at most 0.0015-0.0018 %) with the hardened sequencer and read-out check; no silent stuck-at label change with any checker (`results/cnn/summary.json`) |
| Week 7: read-out check (`RC=1`, `docs/READOUT_CHECK.md`) | Formal: 8 of 8 check-cycle jobs PASS with `RC=1`; the 4 accumulator jobs FAIL without it (`results/formal/rc.jsonl`). Full design (dual radix WM=4 or row+column, `HC=1`, `RC=1`) at N=4: 0 silent, 0 hangs in 20,217,600 simulations over every register class; 6 files, 28,683,200 simulations in all |
| Week 6: hardened sequencer (`HC=1`, `docs/HARDENED_CONTROL.md`) | Formal: 30 of 30 control-fault jobs PASS with `HC=1` at N = 2, 3, 4; 6 of 10 FAIL without it (`results/formal/hctl.jsonl`). Campaign at N=4: 0 silent and 0 hangs in 405,600 control-fault simulations with `HC=1`, against 24,047 silent and 86,400 hangs in 187,200 without; 6 files, 28,683,200 simulations |
| Week 5: dual radix check (`CHK=3`) | Radix lemma for the dual check: 1,040 of 1,040 proved, 144 of 144 controls at N >= 4 found a joint cancellation (`results/formal/lemma_radix_dual.jsonl`). Tile campaign: 4 files at N=4, 18,574,400 simulations |
| Week 3: full-width proof (`docs/FORMAL_PROOF.md`) | Error-form lemma at N=4, K=4, DW=8, AW=32: 96 of 96 register-level queries proved (`results/formal/errform.jsonl`). Radix lemma at DW=8, AW=32, N up to 8, K up to 16: 1,040 of 1,040 proved, 216 of 216 controls found the expected cancellation (`results/formal/lemma_radix.jsonl`) |
| Week 2: weighted scalar checkers (`docs/WEIGHTED_CHECKER.md`) | Formal `results/formal/weighted.jsonl`, 75 jobs at (3,2,2,5): 36 PASS, 22 FAIL, 17 TIMEOUT; all 19 safety FAILs replayed. Tile campaign: 14 more files at N=3, 4 and 8, 62,486,400 simulations; the run times of 10 of them were lost when the machine restarted (`results/manifest.json` has `null`) |

## Results

Network: float accuracy 0.9667, INT8 accuracy 0.9639 (360 test images). RTL logits equal the plain integer reference.

**Tile level, 4x4 array, 8-bit operands, 32-bit accumulators, uniform random operands (400 pairs), flips during the compute window.**
Share of fault points that gave wrong output with no alarm:

| Checker | ACC | ACT | WGT | CTL | CHK |
|---|---|---|---|---|---|
| none | 1.0 | 0.29944 | 0.29981 | 0.49921 | n/a |
| scalar, equal weights | 0.0 | 0.00031 (0.00006-0.00062) | 0.00050 (0.00019-0.00088) | 0.14992 | 0.0 |
| scalar, odd weights | 0.0 | 0.0 | 0.00006 (0-0.00025) | 0.15 | 0.0 |
| scalar, powers of two (WM=2) | 0.0 | 0.00050 (0.00019-0.00088) | 0.00050 (0.00019-0.00094) | 0.14992 | 0.0 |
| scalar, radix 2^DW (WM=3) | 0.0 | 0.0 | 0.0 | 0.14988 | 0.0 |
| scalar, radix 2^(DW+clog2 K) (WM=4) | 0.0 | 0.0 | 0.0 | 0.14971 | 0.0 |
| row + column | 0.0 | 0.0 | 0.0 | 0.14979 | 0.0 |

Brackets are 95 % intervals as written by `analysis/summarize.py`. Since week 2 the bootstrap is seeded per campaign file, so adding files no longer moves other intervals; two upper bounds above moved by that change (0.00087 to 0.00088, 0.00019 to 0.00025). ACC, ACT, WGT, CTL, CHK are the register classes in `docs/THREAT_MODEL.md`.

**Register bits with at least one silent case, scalar checker, equal weights, compute-window flips** (`docs/figures/fig_blindspot_sites.png`):

| N | ACT, uniform | WGT, uniform | ACT, real tiles | WGT, real tiles |
|---|---|---|---|---|
| 2 | 0 of 32 | 0 of 32 | 0 of 32 | 0 of 32 |
| 3 | 24 of 72 | 24 of 72 | 24 of 72 | 0 of 72 |
| 4 | 64 of 128 | 64 of 128 | 64 of 128 | 0 of 128 |
| 8 | 128 of 512 | 320 of 512 | 192 of 512 | 0 of 512 |

N=8 used 100 operand pairs, so those counts can understate. The values 0, 24 and 64 for N = 2, 3 and 4 equal (N-2)*N*8, the number of
activation-register bits that can escape: a cancellation needs at least two downstream PEs, which only the registers with
j <= N-3 have (N-2 per row), and since the flip size e factors out of the weighted error, every bit of such a register can
escape (`docs/WEIGHTED_CHECKER.md`). The N=8 counts stay below it because only 100 operand pairs were run. "Real tiles" are tiles taken from MLP inference; there the WGT blind spot never fired.

**Check cycle and stuck-at, N=4, uniform data.** A flip of an accumulator bit at the edge that ends the check cycle was silent for all 512 accumulator
bits under every checker, including none. Stuck-at faults in accumulators were detected under the scalar and row+column checkers (silent share 0.0);
stuck-ats in ACT and WGT had a small silent share under the scalar checker (about 0.001) and none under row+column. `done` stuck at 1 and counter faults
give silent corruption or a hang under every checker.

**Application level** (`results/summary/ai_*_summary.csv`, `docs/figures/fig_ai_bit_position.png`). Transient flips, 4,000 per checker:

| Checker | Top-1 label changed | Changed with no alarm | Hangs |
|---|---|---|---|
| none | 490 | 490 | 21 |
| scalar | 459 | 32 (rate 0.8 %, interval 0.57-1.13 %) | 17 |
| row + column | 380 | 24 (rate 0.6 %, interval 0.40-0.89 %) | 8 |

All 32 and all 24 silent label changes were accumulator flips in the check cycle. Among 400 permanent stuck-ats per checker, the undetected ones that
changed a label were 1 (scalar) and 2 (row+column), all in control registers; 3 and 1 hung.
Without a checker, none of 589 accumulator flips in bits 0-7 changed a label, 2 of 315 in bits 8-11 did, 24 of 291 in bits 12-15, and about a third in bits 16-31.
Check-cycle accumulator flips with the scalar checker changed a label in 0 % of 91 (bits 0-11), 12.1 % of 33 (bits 12-15) and 26.2 % of 107 (bits 16-31) cases;
with row+column, 0 % of 67, 0 % of 20 and 24.7 % of 97.

**Formal** (bounded, SMT; PASS means no counterexample within the stated size, FAIL carries a replayed counterexample).
At (N,K,DW,AW) = (2,2,2,4), for the scalar checker (equal and odd weights) and the full checker, compute-window flips, stuck-at-0 and stuck-at-1 in ACC, ACT,
WGT and CHK all PASS. FAILs under every checker: accumulator flip in the check cycle; a counter flip and `done` stuck at 1 (silent corruption); a counter flip
as a liveness failure (hang). With no checker, compute-window ACC, ACT and WGT faults FAIL, as expected.
At (3,2,2,4), the scalar checker FAILs for ACT and WGT in all three fault modes, with equal and with odd weights (12 cells). The full checker (equal weights
only was run) PASSES every compute-window ACC, ACT, WGT and CHK cell. Six scalar-checker accumulator jobs at N=3 hit the 60 s limit; they are TIMEOUT, not PASS.

## What this does not show

- **Formal scale.** Proofs hold only at 2-bit operands (a few 3-bit cases) and the stated N, K, AW. A PASS is a bounded proof (UNSAT) for those sizes. At 4-bit
  operands and 8-bit accumulators, N=2, both z3 and Bitwuzla timed out. The difficulty is the identity "sum of products = product of sums". Nothing is proven at
  8/32 bits.
- **Unproven lemma.** Formal verdicts assume the fault-free array and checker are correct. That is supported by simulation (tests, and exhaustive checks at
  small widths), not proved at full width.
- **Single fault.** One fault per run. No multiple faults, no correlated faults.
- **Buffers.** The activation and weight buffers are assumed ECC-protected and are not fault sites.
- **Control logic.** Not hardened. The control-fault rows above are a property of this sequencer, not of ABFT.
- **Model.** A tiny MLP on the digits dataset. Nothing here says how a transformer or a large CNN behaves.
- **Blind-spot rate.** Rare on random data (about 3 in 10,000 flips at N=4), so a rate estimated from few samples is uncertain; the site counts above are more reliable than the rates.
- **Area.** Generic yosys cell counts, not a cost claim in a real library. With the checker arithmetic sized (`OPT=1`, week 4), relative to no checker, at
  N=4, K=4, DW=8, AW=32: scalar equal weights +24.6 %, odd weights +57.6 %, WM=2 +29.0 %, WM=3 +74.4 %, WM=4 +90.9 %, row+column +77.8 %. At N=8: equal
  weights +18.0 %, WM=3 +66.3 %, WM=4 +84.4 %, row+column +53.9 %. The radix checkers' predictor multiplier grows with N^2, so they are no cheaper than
  full row+column (`docs/WEIGHTED_CHECKER.md`). The dual radix check (week 5): +70.6 % / +75.4 % (WM=3 / WM=4) at N=4, +51.7 % / +55.4 % at N=8,
  the same as row+column within noise. Identical logic varied by up to about 3 % between runs, so small differences are noise.
- **Weighted checkers.** The closures claimed for WM=3 (single-cycle operand flips) and WM=4 (also stuck-at) are now proved at DW=8, AW=32 for N=4
  (`docs/FORMAL_PROOF.md`), assuming the fault-free checker raises no false alarm; that assumption is tested but not proved at full width. The error-form
  step was run on the N=4 tile only, and the linear check-sum step is read off the RTL.
- **Untested.** `flow/sg13g2/` (the ORFS configuration for IHP SG13G2) has never been run. The GitHub Actions workflow runs and passed on the week-1 and week-2 pushes.
- **Literature.** `docs/PRIOR_ART.md` lists every entry as not read in full. No novelty claim should be made until the papers are read and the check is repeated.
- **Licence.** MIT (see `LICENSE`).

## Setup used

Python 3.13.18; numpy 2.5.5, scikit-learn 1.10.0, pytest 9.2.0, verilator 5.54.0 (PyPI wrapper, command `verilator-cli`), yowasp-yosys 0.72, bitwuzla 0.11.1, z3-solver 5.5.0.
Machine: 2 cores, no GPU. yowasp-yosys is a WASI build that sees only its working directory, so `formal/run_formal.py` copies sources into its work folder.
`tools/make_shims.sh DIR` writes `yosys`, `yosys-smtbmc` and `yosys-witness` wrappers; set `SDC_TOOLS=DIR`. There is no standalone `abc`, so SymbiYosys engines that need
it are unavailable; the Bitwuzla flow (`formal/bmc.py`) is the default. Seeds: tile campaign 20261218, application campaign 20261219; each output file has its own derived seed.

## Plan and gate

See `docs/PLAN.md`. Go or no-go at the end of week 3: either a lemma-based proof at 8/32 bits for N >= 3, or a clear, explainable structure on a real quantised
model rather than the digits MLP. If neither holds, ship the repository and a preprint and stop.
