# Plan, gates and venues

Goal: a paper whose contribution is (1) a machine-checked classification of the faults an ABFT-protected INT8 matmul array cannot detect,
(2) a measurement of how many of those reach a model's output, (3) an open benchmark (RTL, injection harness, scorer, results).

## Milestones
1. **Scaffold (done in this repository)**: RTL with injection hooks and three checker variants, independent model, harness, tests, bounded proofs at tiny sizes, tile and application campaigns.
2. **Week 2 (done): weighted scalar checkers.** Powers of two do not close the scalar blind spot; radix weights 2^(DW*i) close it for single-cycle operand
   flips and 2^((DW+clog2 K)i) also for stuck-at faults, by an argument that holds for all N, K, DW, AW (`docs/WEIGHTED_CHECKER.md`). Formal runs find the escapes
   but do not prove the closures; a sized checker for a fair cost figure is still to do.
3. **Gate, end of week 3 - go / no-go.** Go if one of these holds, no-go otherwise (then ship the repository + preprint and stop):
   **Outcome (20 Dec 2026): the first condition is met, so go.** At DW=8, AW=32, N=4 the error-form lemma is proved from the RTL for every
   activation and weight register fault, and the radix lemma for N up to 8; together they show WM=3 / WM=4 detect those faults, assuming
   fault-free checker correctness (`docs/FORMAL_PROOF.md`).
   - the formal flow proves a non-trivial claim at the real operand widths (DW=8, AW=32) for N >= 3, by a lemma decomposition (see below), or
   - the application-level measurement shows a clear, explainable structure (e.g. SDC-to-top-1 propagation depends strongly on accumulator bit position and on layer), on a real quantised model rather than the digits MLP.
4. Week 4 (done): sized checker arithmetic (`OPT=1`); the radix checker is no cheaper than full row+column (`docs/WEIGHTED_CHECKER.md`).
   Week 5 (done): two one-directional radix scalars (`CHK=3`): proved, but no cheaper than row+column within noise.
   Week 6 (done): hardened sequencer (`HC=1`): no silent or hung result from control faults (`docs/HARDENED_CONTROL.md`).
   Week 7 (done): read-out check (`RC=1`): no known single register-fault escape in the full design (`docs/READOUT_CHECK.md`).
   Week 8 (done): INT8 CNN on Fashion-MNIST, network-level campaign on seven designs (`docs/CNN_CAMPAIGN.md`).
5. Weeks 4-8: scale the model (a small CNN / transformer block with real INT8 PTQ), larger arrays, hardened sequencer variant (the control-logic holes), area/timing on SG13G2 (flow stub is untested).
6. Weeks 8-12: write, internal review, re-run the literature check.

## The formal scaling problem (measured, see docs/STATUS.md)
Monolithic bit-blasting proves the full-ABFT claims at 2-bit operands and a few 3-bit cases within a minute or so, and times out at 4-bit operands.
The difficulty is the arithmetic identity "sum of products = product of sums" that relates the checker's predictor to the array. Planned decomposition:
1. L1: fault-free correctness of array and checker (identity proof at small widths; exhaustive/random simulation at full widths).
2. L2: single-fault error-structure lemmas (a PE fault confines its error to a row, column or element; per-site error magnitudes are +-2^b * operand).
3. L3: detection from the error structure (linear algebra mod 2^AW), proven symbolically for all N, K, with the weights as parameters.
   Week 2 gave L3 on paper for the radix weights; week 3 machine-checked it at DW=8, AW=32 for N up to 8, and proved L2 from the RTL for
   activation and weight registers at N=4 (`docs/FORMAL_PROOF.md`). L1 at full width is still open.
Each lemma has a different tool (SAT at small width, exhaustive enumeration over operand pairs for the multiplier lemma, algebraic proof).

## Venues (check the calls; dates move)
Realistic: reliability/test venues (VTS, IOLTS, DFT) or a verification-methodology venue (DVCon Europe) if framed as methodology; SELSE as a non-archival workshop.
Stretch: a top-tier architecture or design-automation venue, which needs hardware evidence or a general theorem plus a senior co-author. Not a plan: main-track ISCA/MICRO/DAC.

## Disclosure
Venues (IEEE among them) require disclosure of AI tools used in preparing a paper; check the submission rules and disclose as required.
