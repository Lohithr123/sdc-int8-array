"""Network-level fault campaign: the INT8 Fashion-MNIST CNN (sdcbench/cnn.py) run tile by tile on the sdc_tile RTL.

    python -m sdcbench.cnn_campaign [--quick]

For each tile design:
  transient  one bit flip (any register bit, any cycle up to the check cycle) in ONE tile execution of one batch of
             four test images. Only that execution goes through the RTL; every other tile is fault-free, and the
             tests show fault-free tiles equal the exact product, so the rest of the network is computed exactly.
             When the faulty tile's output is wrong and no alarm is raised, the corrupted product is substituted
             and the network is run on to its logits.
  permanent  one stuck-at bit for every tile execution of 48 test images, every tile through the RTL.
A label change counts as silent only when no tile of that image raised an alarm and none hung.
Outputs: results/cnn/transient_<tag>.npz, results/cnn/permanent_<tag>.csv, results/cnn/summary.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sdcbench import cnn                                     # noqa: E402
from sdcbench.campaign import DETECTED, FALSE_ALARM, HANG, OUTCOMES, SDC, classify   # noqa: E402
from sdcbench.config import CLASSES, Cfg, MODE_FLIP, MODE_SA0, MODE_SA1               # noqa: E402
from sdcbench.nn import TiledLayer, run_layer                 # noqa: E402
from sdcbench.sim import Sim                                  # noqa: E402

OUT = ROOT / "results" / "cnn"
SEED = 20261221
DESIGNS = [Cfg(4, 4, 8, 32, 0, 0), Cfg(4, 4, 8, 32, 1, 0), Cfg(4, 4, 8, 32, 3, 4), Cfg(4, 4, 8, 32, 2, 0),
           Cfg(4, 4, 8, 32, 1, 0, 1, 1), Cfg(4, 4, 8, 32, 3, 4, 1, 1), Cfg(4, 4, 8, 32, 2, 0, 1, 1)]


class Net:
    """The quantised CNN and the golden layer inputs of the first n_img test images, in batches of four."""

    def __init__(self, n_img: int, xq=None, y=None):
        self.q = cnn.load_model()
        if xq is None:
            _, _, Xte, yte = cnn.load()
            xq, y = cnn.qinput(Xte[:n_img]), yte[:n_img]
        self.xq, self.y = xq[:n_img], y[:n_img]
        self.W = [w.astype(np.int64) for w in (self.q.W1, self.q.W2, self.q.W3)]
        self.ref = cnn.logits(self.q, self.xq)
        self.pred = self.ref.argmax(1)
        self.nb = n_img // 4
        X1 = cnn.layer_inputs_1(self.xq)                       # (n*576, 25)
        X2 = cnn.after_1(self.q, X1 @ self.W[0], n_img)        # (n*64, 200)
        X3 = cnn.after_2(self.q, X2 @ self.W[1], n_img)        # (n, 256)
        self.X = [X1.astype(np.int16), X2.astype(np.int16), X3.astype(np.int16)]
        self.rows = [576, 64, 1]                               # rows per image in each layer

    def batch_inputs(self, layer: int, b: int) -> np.ndarray:
        r = self.rows[layer]
        return self.X[layer][b * 4 * r:(b + 1) * 4 * r].astype(np.int64)

    def run_from(self, layer: int, Y: np.ndarray, b: int) -> np.ndarray:
        """Logits of batch b when the products of `layer` are Y (exact elsewhere)."""
        if layer == 0:
            Y = cnn.after_1(self.q, Y, 4) @ self.W[1]
            layer = 1
        if layer == 1:
            Y = cnn.after_2(self.q, Y, 4) @ self.W[2]
        return cnn.after_3(self.q, Y)


def transient(net: Net, cfg: Cfg, n: int, max_eval: int, rng, keep_logits: bool = False) -> dict:
    sim = Sim(cfg)
    TL = [TiledLayer(cfg, w) for w in net.W]
    per = [(4 * net.rows[i] // cfg.N) * TL[i].nj * TL[i].nk for i in range(3)]    # tile executions per batch
    cum = np.cumsum([0] + per)
    b = rng.integers(0, net.nb, n)
    e = rng.integers(0, cum[-1], n)
    site = rng.integers(0, cfg.nsites, n)
    cyc = rng.integers(0, cfg.T + 1, n)
    layer = np.searchsorted(cum, e, side="right") - 1
    loc = e - cum[layer]
    A = np.zeros((n, cfg.N, cfg.K), np.int64)
    W = np.zeros((n, cfg.K, cfg.N), np.int64)
    gjk = np.zeros((n, 3), np.int64)
    for L in range(3):
        idx = np.nonzero(layer == L)[0]
        nj, nk = TL[L].nj, TL[L].nk
        g, rem = np.divmod(loc[idx], nj * nk)
        j, k = np.divmod(rem, nk)
        gjk[idx] = np.stack([g, j, k], 1)
        for t, i in enumerate(idx):
            X = net.batch_inputs(L, b[i])
            Xp = np.zeros((X.shape[0], TL[L].kp), np.int64)
            Xp[:, :X.shape[1]] = X
            A[i] = Xp[g[t] * cfg.N:(g[t] + 1) * cfg.N, k[t] * cfg.K:(k[t] + 1) * cfg.K]
            W[i] = TL[L].Wp[k[t] * cfg.K:(k[t] + 1) * cfg.K, j[t] * cfg.N:(j[t] + 1) * cfg.N]
    out = sim.run(sim.make_requests(A, W, MODE_FLIP, site.astype(np.int32), cyc.astype(np.int32)))
    C = out[:, 3:].reshape(n, cfg.N, cfg.N).astype(np.int64)
    gold = np.einsum("mnk,mkj->mnj", A, W)
    o = classify(out[:, 0], out[:, 1], C, gold)
    flips = np.full(n, -1, np.int8)                            # -1: not evaluated (not silent, or over the cap)
    kept = {}
    sdc = np.nonzero(o == SDC)[0]
    ev = sdc if len(sdc) <= max_eval else np.sort(rng.choice(sdc, max_eval, replace=False))
    for i in ev:
        L, (g, j, k) = int(layer[i]), gjk[i]
        Y = net.batch_inputs(L, b[i]) @ net.W[L]
        r0, c0 = g * cfg.N, j * cfg.N
        nc = min(cfg.N, Y.shape[1] - c0)
        if nc > 0:
            Y[r0:r0 + cfg.N, c0:c0 + nc] += (C[i] - gold[i])[:, :nc]
        lg = net.run_from(L, Y, b[i])
        flips[i] = int((lg.argmax(1) != net.pred[b[i] * 4:(b[i] + 1) * 4]).sum())
        if keep_logits:
            kept[int(i)] = lg
    cls = np.array([cfg.decode(int(s))[0] for s in site])
    r = dict(site=site.astype(np.int32), cycle=cyc.astype(np.int8), layer=layer.astype(np.int8),
             outcome=o, flips=flips, cls=np.array([CLASSES.index(c) for c in cls], np.int8))
    if keep_logits:
        r["logits"] = kept
    return r


def permanent(net: Net, cfg: Cfg, n_fault: int, n_batch: int, rng) -> list:
    sim = Sim(cfg)
    TL = [TiledLayer(cfg, w) for w in net.W]
    nimg = 4 * n_batch
    x0 = net.X[0][:nimg * 576].astype(np.int64)
    ref = net.pred[:nimg]
    rows = []
    for f in range(n_fault):
        mode = MODE_SA0 if f % 2 == 0 else MODE_SA1
        site = int(rng.integers(0, cfg.nsites))
        alarm_img = np.zeros(nimg, bool)
        hang_img = np.zeros(nimg, bool)
        Y, al, hg, _ = run_layer(sim, TL[0], x0, mode, site, 0)
        alarm_img |= al.reshape(nimg, -1).any(1)
        hang_img |= hg.reshape(nimg, -1).any(1)
        X2 = cnn.after_1(net.q, Y, nimg)
        Y, al, hg, _ = run_layer(sim, TL[1], X2, mode, site, 0)
        alarm_img |= al.reshape(nimg, -1).any(1)
        hang_img |= hg.reshape(nimg, -1).any(1)
        X3 = cnn.after_2(net.q, Y, nimg)
        Y, al, hg, _ = run_layer(sim, TL[2], X3, mode, site, 0)
        alarm_img |= np.repeat(al, cfg.N)[:nimg]
        hang_img |= np.repeat(hg, cfg.N)[:nimg]
        pred = cnn.after_3(net.q, Y).argmax(1)
        flip = pred != ref
        c_, reg, bit = cfg.decode(site)
        rows.append((f, mode, site, c_, reg, bit, int(flip.sum()), int((flip & ~alarm_img & ~hang_img).sum()),
                     int(alarm_img.sum()), int(hang_img.sum()), int((pred == net.y[:nimg]).sum())))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    n_img = 200 if a.quick else 1000
    n_tr, max_eval = (5000, 500) if a.quick else (200000, 10000)
    n_perm, n_batch = (6, 2) if a.quick else (80, 12)
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    net = Net(n_img)
    summary = {"float_acc": net.q.float_acc, "int8_acc_10k": net.q.int8_acc, "n_img": n_img,
               "int8_acc_campaign_images": float((net.pred == net.y).mean()), "seed": SEED,
               "n_transient": n_tr, "max_eval": max_eval, "n_permanent": n_perm, "perm_images": 4 * n_batch,
               "designs": {}}
    for d, cfg in enumerate(DESIGNS):
        rng = np.random.default_rng([SEED, d])
        t1 = time.time()
        r = transient(net, cfg, n_tr, max_eval, rng)
        np.savez_compressed(OUT / f"transient_{cfg.tag()}.npz", **r)
        o, fl = r["outcome"], r["flips"]
        n_sdc = int((o == SDC).sum())
        ev = fl >= 0
        img_flip = int(fl[ev].sum())
        rows = permanent(net, cfg, n_perm, n_batch, rng)
        hdr = "id,mode,site,cls,reg,bit,top1_flips,top1_flips_silent,images_alarmed,images_hung,correct"
        np.savetxt(OUT / f"permanent_{cfg.tag()}.csv", np.array(rows, dtype=object), fmt="%s", delimiter=",",
                   header=hdr, comments="")
        summary["designs"][cfg.tag()] = {
            "transient": {k: int((o == i).sum()) for i, k in enumerate(OUTCOMES)} | {
                "evaluated_silent_tiles": int(ev.sum()), "faults_with_silent_label_change": int((fl > 0).sum()),
                "silent_image_label_changes": img_flip},
            "permanent": {"faults": n_perm, "images_per_fault": 4 * n_batch,
                          "silent_label_changes": int(sum(x[7] for x in rows)),
                          "label_changes": int(sum(x[6] for x in rows)),
                          "faults_with_silent_label_change": int(sum(1 for x in rows if x[7] > 0))},
            "seconds": round(time.time() - t1, 1)}
        print(cfg.tag(), json.dumps(summary["designs"][cfg.tag()]), flush=True)
    summary["seconds"] = round(time.time() - t0, 1)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
