# sdc-int8-array

**Which hardware faults slip past the checksums that protect an AI chip's matrix multiplier, and which of those change the model's answer?**

This repository is an open, reproducible study of **silent data corruption (SDC)** in an INT8 systolic array protected by
algorithm-based fault tolerance (ABFT) checksums. It contains the chip design (RTL), a fault-injection harness that can flip
any flip-flop at any cycle, bounded formal proofs with exact counter-examples, and a campaign that runs a quantised neural
network on the design to measure which faults change its predictions.

> Status: the paper is available as a preprint, [doi:10.5281/zenodo.25502833](https://doi.org/10.5281/zenodo.25502833),
> and is under peer review. See [`docs/STATUS.md`](docs/STATUS.md) for exactly what has and has not been shown, and the
> limits of every number.

## Why this matters

Silent data corruption is a hardware fault that changes a result without crashing anything or raising an error.
Large operators now report it routinely:

- Meta has published on silent data corruption across its CPU fleet ([Dixit et al., 2021](https://arxiv.org/abs/2102.11245)) and
  reports that in AI accelerators it now occurs at about one fault per thousand devices
  ([Meta Engineering, 2025](https://engineering.fb.com/2025/07/22/data-infrastructure/how-meta-keeps-its-ai-hardware-reliable/)).
- Google describes "mercurial cores", a few per several thousand machines ([Hochschild et al., HotOS 2021](https://research.google/pubs/pub50337/)).
- During a 54-day Llama 3 pre-training snapshot, Meta attributed 6 unexpected job interruptions to silent data corruption
  ([Llama 3 paper](https://arxiv.org/abs/2407.21783)).
- Meta, Google, Microsoft, NVIDIA, AMD, Intel and Arm run a joint Open Compute Project workstream on the problem
  ([OCP, 2024](https://www.opencompute.org/blog/computings-hidden-menace-the-ocp-takes-action-against-silent-data-corruption-sdc)).

Most defences catch SDC after deployment (fleet testing, quarantining machines, comparing replicas). On-chip checksums can
catch it earlier and more cheaply, but random fault-injection only *samples* faults: it cannot show that a fault is
*always* caught, or say which escaping faults actually matter to the model. This project targets both questions at design time.

## What is here

| Path | Contents |
|---|---|
| `rtl/` | `sdc_tile`: N x N output-stationary tile, signed DW-bit operands, wrapping AW-bit accumulators, a fault-injection hook on every register bit, checker variants: none, light scalar (equal, odd, power-of-two and radix weights), dual radix scalar, full row+column; optional duplicated sequencer and read-out check |
| `sdcbench/` | Independent cycle-accurate Python model, Verilator batch-harness driver, fault-campaign runner, small INT8 MLP (scikit-learn digits) run tile by tile on the RTL |
| `sim/harness.cpp` | Verilator batch harness |
| `formal/` | yosys to SMT2 to bounded model checking (Bitwuzla); every counter-example replayed in the model and the RTL; exhaustive cross-check at tiny widths |
| `analysis/summarize.py` | Aggregation, Wilson and bootstrap intervals, summary tables |
| `tests/` | pytest suite: layout, fault-free equivalence, RTL against model under faults, ABFT properties, network |
| `results/` | Raw campaign data, formal results, summary CSVs |
| `docs/` | [`THREAT_MODEL.md`](docs/THREAT_MODEL.md), [`STATUS.md`](docs/STATUS.md), [`PLAN.md`](docs/PLAN.md), [`PRIOR_ART.md`](docs/PRIOR_ART.md), [`WEIGHTED_CHECKER.md`](docs/WEIGHTED_CHECKER.md), [`FORMAL_PROOF.md`](docs/FORMAL_PROOF.md), [`HARDENED_CONTROL.md`](docs/HARDENED_CONTROL.md), [`READOUT_CHECK.md`](docs/READOUT_CHECK.md), [`CNN_CAMPAIGN.md`](docs/CNN_CAMPAIGN.md), figures |
| `flow/sg13g2/` | Open-source ASIC flow configuration for IHP SG13G2 (untested stub) |

## Quick start

Linux, macOS, or WSL on Windows, with Python 3.11+, `make` and a C++ compiler.

```
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt
bash tools/make_shims.sh venv/shim        # yosys / smtbmc wrappers for the YoWASP packages
export SDC_TOOLS=$PWD/venv/shim
make test                                  # 122 tests; a few minutes, mostly building the Verilator models
make formal-tiny crosscheck                # bounded proofs and the exhaustive check at tiny widths
make proof-int8                            # the week-3 proof at 8/32-bit widths (about 2 hours on 2 cores)
make campaigns                             # regenerates results/ (long; try make campaigns-quick first)
```

## Early observations

Details, confidence intervals and limits are in [`docs/STATUS.md`](docs/STATUS.md).

- A flip of an accumulator bit at the edge that ends the check cycle is silent under every checker: a single
  post-hoc check cannot cover it.
- The full row+column checker produced no silent corruption from accumulator, activation, weight or checker-state faults inside the
  compute window, in every campaign and in the bounded proofs at tiny widths.
- The light scalar checker is blind to some activation and weight pipeline-register faults once N >= 3.
- Week 2: weighting the scalar check by powers of two does not remove that blind spot. Radix weights 2^(DW*i) remove it for
  single-cycle flips, and 2^((DW+clog2 K)i) also for stuck-at faults, by an argument for all array sizes and widths, at the
  price of a wider checker; see [`docs/WEIGHTED_CHECKER.md`](docs/WEIGHTED_CHECKER.md).
- Week 3: that claim is now proved by machine at the real widths (8-bit operands, 32-bit accumulators) for a 4x4 tile,
  assuming the checker raises no false alarm without a fault; see [`docs/FORMAL_PROOF.md`](docs/FORMAL_PROOF.md).
- Week 4: with its arithmetic sized, the radix checker still costs about as much as the full row+column checker
  (+74 % against +78 % at N=4) and more at N=8, because its single multiplier grows with N^2.
- Week 5: two one-directional radix checks (`CHK=3`) close the gap with the same proof and grow only with N, but still
  cost the same as full row+column ABFT within noise (+52 % against +54 % at N=8); they need fewer checker registers.
- Week 6: a duplicated, compared sequencer (`HC=1`) removes the control-logic escapes: no silent result and no hang
  from any single control fault, for under 0.3 % extra logic; see [`docs/HARDENED_CONTROL.md`](docs/HARDENED_CONTROL.md).
- Week 7: checking the accumulators as they are read (`RC=1`) closes the last escape. With the dual radix or row+column
  checker, the hardened sequencer and this check, no single register fault gave a silent or hung result in 20 million
  simulations; see [`docs/READOUT_CHECK.md`](docs/READOUT_CHECK.md).
- Week 8: on an INT8 CNN for Fashion-MNIST (88.6 % accuracy), about 1 in 36 transient faults silently changes a
  classification with no checker and about 1 in 600 with any checker alone, almost all through the post-check
  accumulator escape; with the hardened sequencer and read-out check none did in 200,000 faults per design; see
  [`docs/CNN_CAMPAIGN.md`](docs/CNN_CAMPAIGN.md).
- Faults in the control logic (counter, done flag) give silent corruption or a hang under every checker; the sequencer here is not hardened.
- In the unprotected network run, low accumulator bits were masked by the model while high bits often changed the predicted label.

![Share of register bits with a silent case, by checker and fault window](docs/figures/fig_silent_sites.png)

<p float="left">
  <img src="docs/figures/fig_blindspot_sites.png" width="48%" alt="Scalar-check blind spots versus array size" />
  <img src="docs/figures/fig_ai_bit_position.png" width="48%" alt="Faults that change a top-1 label, by accumulator bit" />
</p>

## Limits

Bounded proofs hold only at small operand widths and array sizes; nothing is proven at 8-bit operands with 32-bit
accumulators yet. One fault per run; buffers assumed ECC-protected; the network is a small MLP on the digits dataset.
The prior-art review is not finished ([`docs/PRIOR_ART.md`](docs/PRIOR_ART.md)), so no novelty claim is made here.

## Citing

If you use this work, please cite the preprint:

> L. Ramesh, "Closing the Escapes of Checksum Protection in an INT8 Systolic Array: Formal Analysis, Repair, and
> Network-Level Impact," preprint, Zenodo, 2026. doi:[10.5281/zenodo.25502833](https://doi.org/10.5281/zenodo.25502833)

```bibtex
@misc{ramesh2026sdc,
  author    = {Lohith Ramesh},
  title     = {Closing the Escapes of Checksum Protection in an {INT8} Systolic Array: Formal Analysis, Repair, and Network-Level Impact},
  year      = {2026},
  publisher = {Zenodo},
  note      = {Preprint},
  doi       = {10.5281/zenodo.25502833}
}
```

The software itself can be cited using [`CITATION.cff`](CITATION.cff).

## Licence

MIT, see [`LICENSE`](LICENSE).

## Contact

Lohith Ramesh. Issues and pull requests are welcome; for collaboration, message me on LinkedIn.
