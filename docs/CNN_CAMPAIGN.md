# Week 8: what silent errors do to a real INT8 network

Weeks 1 to 7 counted wrong tile outputs. This week asks the question a reader asks first: does a silent tile error
change what the network decides?

## The network

A small CNN for Fashion-MNIST (Zalando's 28 x 28 clothing images, 10 classes, a standard and much harder benchmark
than MNIST digits): conv 5x5 1 -> 8, ReLU, max-pool; conv 5x5 8 -> 16, ReLU, max-pool; dense 256 -> 10
(`sdcbench/cnn.py`). Trained in float with plain numpy for 10 epochs, then quantised: INT8 weights, inputs in
[0, 127], INT32 accumulation, a right shift after each ReLU. Test accuracy 88.55 % float, **88.56 % INT8** on all 10,000
test images. The INT8 model is committed (`results/cnn/model.npz`, 8.7 kB); `tools/get_fashion_mnist.sh` fetches the
data and checks its SHA-256. CIFAR-10 was not used because its host is not reachable from the machine these runs used.

Each convolution is a matrix product through im2col, cut into 4x4x4 tiles: 5,264 tile executions per image on the
N=4, K=4 tile (INT8 operands, 32-bit accumulators).

## The campaign (`sdcbench/cnn_campaign.py`)

First 1,000 test images (90.2 % correct). For each of seven tile designs:

- **Transient:** 200,000 single bit flips, each in one tile execution of one batch of four images, at a uniformly random
  register bit and cycle (up to and including the check cycle). Only that execution runs on the RTL; the others are
  exact. When the faulty tile is silently wrong, its product is substituted and the network run to its logits; at most
  10,000 such cases per design are evaluated (the rate is scaled back). `tests/test_cnn.py` checks this shortcut
  against running every tile of the network through the RTL and gets identical logits.
- **Permanent:** 80 stuck-at bits, each held for every tile of 48 images, all on the RTL.

A label change is silent when no tile of that image raised an alarm or hung.

## Results (`results/cnn/summary.json`)

| Design | Silent wrong tile, per fault | Silent label change, per transient fault | Hangs | False alarms | Silent label changes, stuck-at (of 3,840 images) |
|---|---|---|---|---|---|
| no checker | 74.0 % | 2.75 % (2.5-3.0 %) | 643 | 0 | 1,138 |
| scalar, equal weights | 6.0 % | 0.18 % (0.16-0.20 %) | 652 | 7,266 | 0 |
| dual radix, WM=4 | 5.3 % | 0.16 % (0.14-0.18 %) | 543 | 25,134 | 0 |
| row + column | 4.6 % | 0.15 % (0.13-0.17 %) | 518 | 45,277 | 0 |
| scalar + hardened sequencer + read-out check | 0.036 % | 0 (at most 0.0018 %) | 0 | 8,873 | 0 |
| dual radix + hardened sequencer + read-out check | 0 | 0 (at most 0.0015 %) | 0 | 28,331 | 0 |
| row + column + hardened sequencer + read-out check | 0 | 0 (at most 0.0015 %) | 0 | 49,894 | 0 |

Brackets: 95 % intervals (exact binomial for the label-change share of the evaluated cases; with no event in 200,000
faults the bound is 3 / 200,000). Hangs and false alarms are counts out of 200,000 transient faults.

What this shows:

- **Without a checker** about one transient fault in 36 silently changes a classification, and 65 of the 80 stuck bits
  silently changed at least one.
- **Every checker on its own** cuts silent label changes by a factor of 15 to 18, and all three end at about the same
  level (0.15-0.18 %). Nearly all of what is left comes from one place: an accumulator bit flipped in the check cycle,
  after the check (307 of 308 evaluated label changes for the scalar, 304 of 304 for the dual, 299 of 299 for
  row+column; the remaining one is a control fault). So the escape that week 7 closed is the one that matters most for a real network; the scalar check's
  operand-register blind spot produced no label change in the cases evaluated here.
- **With the hardened sequencer and the read-out check**, no transient or stuck fault changed a label silently, and
  nothing hung, for all three checkers. The scalar design still has 71 silent wrong tiles (its operand blind spot), but
  none of them changed a label among these images. The dual radix and row+column designs had no silent wrong tile at all.
- **False alarms** follow the checker's state size again: the dual radix design raises about 43 % fewer than
  row+column (28,331 against 49,894), while the scalar raises the fewest.

## Limits

- One small CNN and one dataset; a larger model has more products per decision, and the share of tile errors that
  change a label will differ.
- Faults are injected uniformly per tile execution, so each layer gets faults in proportion to its tile count: about 61 % land
  in the second convolution, 38 % in the first and 1 % in the dense layer (`results/cnn/transient_*.npz`, field `layer`).
- The 10,000-case cap means the no-checker and single-checker label-change rates are estimates scaled from a sample.
- The scalar design's operand blind spot did not change a label here, but it does produce wrong products (71 per
  200,000 faults), so the absence of label changes is a property of this network and these images, not a guarantee.
