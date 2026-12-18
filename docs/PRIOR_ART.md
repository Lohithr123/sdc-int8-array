# Prior art and the gap (working notes)

**Reading status.** Every entry below was taken from a summary of the paper's page or abstract, not from a full-text read.
Each is therefore marked "(not read in full)". Read the primary papers before citing them in a submission, and re-run the
literature check immediately before submitting: the novelty claim below is time-sensitive. DOIs/IDs resolved at the time of writing.

## The industry-stated need
- Open Compute Project, "Silent Data Corruption in AI" white paper (authors from NVIDIA, Meta, Google, AMD) (not read in full).
  As summarised: how hardware faults turn into AI-level degradation is poorly understood; MLPerf does not measure fault robustness,
  so repeatable resilience benchmarks and datasets are needed; algorithm-based fault tolerance inside matrix-multiply kernels is called promising.

## What exists
- Fault-injection study of an Arm Ethos-U55 NPU, Tyagi et al. 2024, arXiv:2404.09317 (not read in full). Commercial fault simulator,
  academic-access IP, nothing released; over 2 million faults per application; SDC defined as a top-1 label mismatch.
- ENFOR-SA, Tonetto et al. 2026, arXiv:2602.00909, listed at IEEE VTS 2026 (not read in full). Open (Verilator + PyTorch) injection into the Gemmini
  mesh, INT8, single transient flips, architectural-vulnerability metric. As summarised: no detection scheme, no formal analysis.
- ABFT detection coverage established by fault injection only: Peltekis et al. 2024, arXiv:2402.10850 (not read in full: reports a few percent to ~20% of
  faults silent, including checker faults hiding array faults, no AI-level measurement); Vacca et al. 2023 (RunSAFER),
  doi:10.1109/iccd58817.2023.00095 (not read in full: single faults, FPGA); Libano et al. 2023 ("Light ABFT"), doi:10.1109/tc.2023.3248282 (not read in full:
  its guarantee is an algebraic identity under exact arithmetic, not a coverage proof).
- SProbe, Napolean et al. 2026, arXiv:2609.19743 (not read in full): GPU, no RTL; blind spots constructed by hand algebraically.
- Formal fault-propagation analysis exists in security/safety hardware: SYNFI, Nasahl et al. 2022, arXiv:2205.04775 (not read in full), and commercial
  formal fault-propagation tools. The method is not new; the application to INT8 ABFT arrays and the link to model outputs is.

## The gap this project targets
For an ABFT-protected INT8 matmul array: **which single faults provably escape detection, and which of those change the model's output?**
(a) a machine-checked classification of blind spots at RTL level, (b) a measurement of how many of them reach the application,
(c) an open, repeatable benchmark so others can compare checkers. The OCP document asks for (c) and (b) explicitly.

## Directions that were considered and dropped
- Comparing verification techniques on the same block: incremental.
- A formal reference for microscaling (MX) numerics: crowded (several 2025-2026 papers on tensor-core numerics models, SMT formalisations, and
  vendor papers using commercial formal tools).

## Risks to the novelty claim
A group may already have a formal blind-spot classification for systolic ABFT that was not found. Search again (arXiv, IEEE Xplore, VTS/IOLTS/DATE/DAC proceedings)
before investing more than the first three weeks. Frame the contribution as the benchmark plus the formal classification, not either alone.
