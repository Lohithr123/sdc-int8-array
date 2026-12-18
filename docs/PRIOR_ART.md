# Prior art and the gap

Week-1 literature check, 18 Dec 2026. Papers marked "(not read in full)" were seen only as a title, abstract or
snippet; everything else was read from its full text. Repeat the check immediately before submitting.

## Bottom line

Three of the project's early observations are already in the literature in some form: checksum blind spots from
errors that cancel, misses caused by control-logic faults, and the dependence of model errors on bit position. What
the search did not find is a machine-checked, RTL-derived classification of which single faults escape a checksum
checker in a systolic array, backed by replayed counter-examples and tied to model-level outcomes. That is the
defensible contribution, and it rests on scaling the formal flow. The closest 2026 paper with "formal" in its title
applies formal bounds to the neural network, not to a hardware checker, so it does not pre-empt this work on what its
abstract says ([Trinh 2026](https://doi.org/10.1109/dft70440.2026.11763169) (not read in full)).

## What is already known

### Coverage is measured, never proven

Every ABFT scheme for systolic arrays found here reports detection coverage from fault injection, and each leaves a
residue it explains rather than proves. The checksum identity goes back to
[Huang 1984](https://doi.org/10.1109/tc.1984.1676475) (not read in full). Light ABFT reduces it to one scalar
comparison per multiplication, proves only the fault-free identity, and detects 97.4% of over 623,000 injected
configuration-memory faults on an FPGA, attributing the remaining 2.6% to the interface, control signals or the
checker itself without measuring that split ([Libano 2023](https://doi.org/10.1109/tc.2023.3248282)). A scalar
checksum on sparse systolic tensor arrays leaves 12.46% of single faults silent with 2:4 sparsity and 20.75% with 1:4,
explained as faults in pipeline registers whose values are never used, with no breakdown by location
([Peltekis 2024](https://doi.org/10.1109/aicas59952.2024.10595917)). RunSAFER reports full stuck-at coverage in
simulation and about 94.6% under FPGA configuration-memory injection
([Vacca 2023](https://doi.org/10.1109/iccd58817.2023.00095)). On GPUs, ABED's claim to detect all output-corrupting
transients is measured, not proven, and corruption after the check is explicitly out of its scope
([Hari 2020](https://doi.org/10.48550/arXiv.2006.04984)). In production, checksum ABFT failed to reliably detect real
silent corruption on unhealthy LLM-training nodes ([Ma 2025](https://doi.org/10.48550/arXiv.2502.12340)).

### Checksums have structural blind spots

Unweighted row and column checksums are blind by construction to errors that cancel, such as equal and opposite
errors on the corners of a rectangle; one 2026 preprint builds such patterns by hand and fixes them with syndrome
decoding, but does not claim a single physical fault produces them
([Napolean 2026](https://doi.org/10.48550/arXiv.2609.19743)). Closer to this project, an open RTL repository shows
that a single fault in a register shared by several results can create equal and opposite errors that the Light ABFT
scalar check misses: 365 missed register errors on a 4x4 output-stationary array with row-by-row readout and 968 on a
weight-stationary one, both closed to zero by a time-weighted ("doubling") checksum
([Reddy 2026](https://github.com/vtejareddy14-crypto/light-abft-systolic-array), a code repository, not peer-reviewed).
That is the same mechanism as this project's scalar-check blind spot for activation and weight pipeline registers,
so the blind spot itself cannot be claimed as a discovery. Errors that travel through processing elements are a
named limitation of ABFT in two further papers: one adds checksums aimed at such "propagation errors" and reports a
1.46x gain in correction coverage ([Kim 2024](https://doi.org/10.1109/isocc62682.2024.10762293) (not read in full)),
and another states that existing ABFT schemes miss many errors that originate in accelerator hardware and proposes
on-the-fly functional checksums instead ([Liu 2024](https://doi.org/10.1109/ats64447.2024.10915421) (not read in full)).

### Control logic and late-pipeline registers dominate the residue

Faults outside the protected datapath are a recurring explanation for what checksums miss. Libano attributes its
residue to control and interface logic; the repository above attributes its remaining misses to controller faults
that corrupt array and checker alike. Gemmini's local control signals spread corruption down a column when flipped
([Tonetto 2026](https://doi.org/10.1109/VTS69484.2026.11563206)), and in Arm's Ethos-U55 a traversal (address
generation) unit is the most SDC-prone block ([Tyagi 2024](https://doi.org/10.1109/ispass61541.2024.00019)).
In a systolic accelerator's pipeline, the 32-bit accumulator groups carry the largest error magnitudes
([Jonckers 2024](https://doi.org/10.48550/arXiv.2405.15381)). None of these studies models a checker, so none
isolates the window between the check and the readout that this project found to hold every residual label change.

### Bit position matters, and this is old news

Only the integer bits of fixed-point values cause wrong top-1 labels in DNN accelerators
([Li 2017](https://doi.org/10.1145/3126908.3126964)), and a 2026 GPU study finds no silent corruption from
accumulator bits 0 to 23 but 5.8% from bits 24 to 31 ([Napolean 2026](https://doi.org/10.48550/arXiv.2609.19743)).
This project's bit-position figure reproduces that pattern; it is a sanity check, not a result.

### Formal methods have barely touched this

The closest formal work proves, with Z3 bounded model checking on a hand-written model, that a reconfiguration
strategy tolerates one permanent multiplier fault in a single 16-bit multiply-accumulate unit, in 50 minutes, and
states the approach does not scale; it covers no checksum scheme and no model-level effect
([Faure-Gignoux 2024](https://doi.org/10.1109/les.2024.3439859)). Probabilistic model checking has been used to
estimate how permanent faults in a TPU-like array affect classification, at 4-bit widths and with no detection scheme
([Kundu 2020](https://doi.org/10.1109/iolts50870.2020.9159704) (not read in full)). The nearest recent work maps
single upsets in an 8x8 systolic array to tensor coordinates with an RTL-validated fault-pattern library, then bounds
the network's output with linear relaxation, giving certified per-PE vulnerability maps; by its abstract it models no
checker and proves nothing about the hardware itself ([Trinh 2026](https://doi.org/10.1109/dft70440.2026.11763169)
(not read in full)). Its 18 references support that reading: they are neural-network verifiers such as CROWN,
β-CROWN and mixed-integer programming, plus fault-injection tools, with no ABFT or hardware model-checking paper among
them. Its fault-pattern library and this project's counter-examples describe the same physical phenomenon from
opposite ends, so the paper must be read and cited. The only paper citing Faure-Gignoux so far combines simulation-based
fault injection with formal verification for functional safety, but OpenAlex holds no abstract for it
([Shao 2026](https://doi.org/10.1016/j.micpro.2026.105374) (not read in full)). A cross-layer study that traces beam-induced
errors in tensor processing units to mispredictions is due at SC 2026
([Tonetto 2026b](https://blogs.ubc.ca/dependablesystemslab/2026/07/19/the-anatomy-of-a-misprediction-tracking-terrestrial-and-orbital-radiation-induced-errors-in-systolic-arrays/)
(not read in full)).

## The gap, restated

For a checksum-protected INT8 systolic array: which single faults provably escape each checker, why (shared
registers, the check-to-readout window, control logic), and which of those change the model's output. The pieces
that look new are (a) bounded proofs and solver-found, RTL-replayed counter-examples rather than sampled coverage,
(b) a single harness comparing scalar, weighted and row-plus-column checkers site by site, and (c) the link from each
escape class to model-level label changes.

## Consequences for the plan

1. Read [Trinh 2026](https://doi.org/10.1109/dft70440.2026.11763169), [Kim 2024](https://doi.org/10.1109/isocc62682.2024.10762293) and [Liu 2024](https://doi.org/10.1109/ats64447.2024.10915421) in full before week 2 ends; all three are paywalled.
2. Cite the Light ABFT repository for the scalar blind spot and position this work as its formal explanation, not its discovery.
3. Add the time-weighted checksum as a fourth checker and try to prove, not just simulate, that it closes the pipeline-register escapes.
4. The formal route is now the main differentiator: the application-level route alone overlaps ENFOR-SA, Tyagi and Li.
5. Treat control-logic escapes and the post-check window as known risks that the paper quantifies, not discoveries.
