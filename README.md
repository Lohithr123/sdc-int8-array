# sdc-int8-array

An open, reproducible benchmark and a bounded formal study of **silent data corruption (SDC) in an
ABFT-protected INT8 matrix-multiply array**.

Research question: for an INT8 output-stationary systolic tile protected by algorithm-based fault tolerance
(ABFT) checksums, which single faults provably escape detection, and which of those change a model's output?

This is a scaffold with first results, not a finished paper. Read `docs/STATUS.md` for what has and has not been
shown, and what limits every number below.

## What is here

| Path | Contents |
|---|---|
| `rtl/` | `sdc_tile`: N x N output-stationary tile, signed DW-bit operands, wrapping AW-bit accumulators, a fault-injection hook at every register bit, three checker variants (none, light scalar, full row+column) |
| `sdcbench/` | Independent cycle-accurate Python model, Verilator batch harness driver, fault-campaign runner, small INT8 MLP (scikit-learn digits) run tile by tile on the RTL |
| `sim/harness.cpp` | Verilator batch harness |
| `formal/` | yosys to SMT2 to bounded model checking (Bitwuzla), counterexample replay in model and RTL, exhaustive cross-check at tiny widths |
| `analysis/summarize.py` | Aggregation, Wilson and bootstrap intervals, summary tables |
| `tests/` | pytest suite (layout, fault-free equivalence, RTL against model under faults, ABFT properties, network) |
| `results/` | Raw campaign data, formal results (`results.jsonl`, `exhaustive.json`), summary CSVs |
| `docs/` | `THREAT_MODEL.md`, `PRIOR_ART.md`, `PLAN.md`, `STATUS.md`, `figures/` |
| `flow/sg13g2/` | Open-source ASIC flow configuration (untested stub) |

## Quick start

```
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt
bash tools/make_shims.sh venv/shim        # yosys / smtbmc wrappers for the yowasp packages
export SDC_TOOLS=$PWD/venv/shim
make test                                  # 44 tests; about 3 minutes on 2 cores, mostly building the Verilator models
make formal-tiny crosscheck                # bounded proofs and the exhaustive check at tiny widths
make campaigns                             # regenerates results/ (long on 2 cores; use campaigns-quick first)
```

`docs/STATUS.md` lists the exact tool versions used. Paths and options of `tools/make_shims.sh` should be
checked against your install before relying on it.

## Headline observations (details, intervals and limits in `docs/STATUS.md`)

- A flip of an accumulator bit at the edge that ends the check cycle is always silent, whatever the checker.
  One post-hoc check cannot cover it. This is the only residual path to a wrong top-1 label in the
  application campaign with either checker.
- The full row+column checker produced no silent corruption from accumulator, activation, weight or checker-state
  faults inside the compute window, in every campaign and in the bounded proofs at tiny widths.
- The light scalar checker is blind to some activation and weight pipeline-register faults once N >= 3.
  Silent cases are rare on random data and absent at N = 2.
- Faults in the control logic (counter, done flag) give silent corruption or a hang under every checker. The
  control logic here is not hardened.
- Accumulator bit position matters for the model: in the unprotected run none of the 589 flips of bits 0-7 changed a label, while about a third of flips of bits 16 and up did.

## Licence and attribution

No licence file is included. The author must choose a licence before publishing.
The repository contains no commit history; initialise it under your own identity.
