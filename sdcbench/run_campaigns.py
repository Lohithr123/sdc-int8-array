#!/usr/bin/env python3
"""Fault-injection campaigns on the sdc_tile RTL (Verilator).  Writes raw per-fault outcomes only;
aggregation, confidence intervals and figures are done in analysis/summarize (separate step).

  python -m sdcbench.run_campaigns tile  [--quick]    tile-level exhaustive-grid campaigns
  python -m sdcbench.run_campaigns ai    [--quick]    application-level (tiny INT8 MLP) campaigns

Outputs: results/campaign/*.npz, results/ai/*.csv, results/manifest.json
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sdcbench import nn  # noqa: E402
from sdcbench.campaign import OUTCOMES, Plan, SDC, classify, run_plan  # noqa: E402
from sdcbench.config import Cfg, MODE_FLIP, MODE_SA0, MODE_SA1  # noqa: E402
from sdcbench.model import golden  # noqa: E402
from sdcbench.sim import Sim  # noqa: E402

OUT = ROOT / "results"
SEED = 20261218
FORCE = False


def manifest(extra: dict):
    OUT.mkdir(exist_ok=True)
    p = OUT / "manifest.json"
    m = json.loads(p.read_text()) if p.exists() else {}
    runs = m.setdefault("runs", {})
    for k, v in extra.items():                       # merge per-file records: a resumed run keeps earlier ones
        if k in runs and isinstance(v, dict) and "files" in v:
            runs[k].setdefault("files", {}).update(v["files"])
            runs[k].update({kk: vv for kk, vv in v.items() if kk != "files"})
        else:
            runs[k] = v
    m["python"] = platform.python_version()
    m["numpy"] = np.__version__
    p.write_text(json.dumps(m, indent=1, sort_keys=True))


def real_tiles(cfg: Cfg, n: int, rng) -> tuple[np.ndarray, np.ndarray]:
    """Tile operands taken from real inference of the quantised MLP (post-ReLU activations, trained weights)."""
    m = nn.build(0)
    l1, l2 = nn.TiledLayer(cfg, m.W1), nn.TiledLayer(cfg, m.W2)
    A1, W1, _ = l1.requests(m.Xq.astype(np.int64))
    h = np.clip(np.maximum(m.Xq.astype(np.int64) @ m.W1.astype(np.int64) + m.b1, 0) >> m.sh, 0, 127)
    A2, W2, _ = l2.requests(h)
    A = np.concatenate([A1, A2])
    W = np.concatenate([W1, W2])
    idx = rng.choice(len(A), n, replace=False)
    return A[idx], W[idx]


def tile_campaigns(quick: bool):
    cfgs = [Cfg(4, 4, 8, 32, 0, 0), Cfg(4, 4, 8, 32, 1, 0), Cfg(4, 4, 8, 32, 1, 1), Cfg(4, 4, 8, 32, 2, 0),
            Cfg(2, 4, 8, 32, 1, 0), Cfg(3, 4, 8, 32, 1, 0), Cfg(8, 4, 8, 32, 1, 0), Cfg(8, 4, 8, 32, 2, 0),
            # week 2: wide-weight scalar checkers
            Cfg(4, 4, 8, 32, 1, 2), Cfg(4, 4, 8, 32, 1, 3), Cfg(4, 4, 8, 32, 1, 4),
            Cfg(3, 4, 8, 32, 1, 3), Cfg(3, 4, 8, 32, 1, 4), Cfg(8, 4, 8, 32, 1, 3), Cfg(8, 4, 8, 32, 1, 4),
            # week 5: dual radix scalar check
            Cfg(4, 4, 8, 32, 3, 3), Cfg(4, 4, 8, 32, 3, 4),
            # week 6: hardened sequencer
            Cfg(4, 4, 8, 32, 1, 0, 1), Cfg(4, 4, 8, 32, 3, 4, 1), Cfg(4, 4, 8, 32, 2, 0, 1),
            # week 7: read-out check, with the hardened sequencer (the full design)
            Cfg(4, 4, 8, 32, 1, 0, 1, 1), Cfg(4, 4, 8, 32, 3, 4, 1, 1), Cfg(4, 4, 8, 32, 2, 0, 1, 1)]
    nd = {"uniform": 40 if quick else 400, "real": 40 if quick else 400}
    (OUT / "campaign").mkdir(parents=True, exist_ok=True)
    info = {}
    for cfg in cfgs:
        t0 = time.time()
        sim = Sim(cfg)
        big = cfg.N >= 8
        for dist in ("uniform", "real"):
            f = OUT / "campaign" / f"tile_{cfg.tag()}_{dist}.npz"
            if f.exists() and not FORCE:
                print("skip (exists)", f.name, flush=True)
                continue
            rng = np.random.default_rng([SEED, zlib.crc32(f"{cfg.tag()}_{dist}".encode())])   # per-file seed: reruns are independent
            n = max(8, nd[dist] // (4 if big else 1))
            if dist == "uniform":
                lo, hi = -2 ** (cfg.DW - 1), 2 ** (cfg.DW - 1)
                A = rng.integers(lo, hi, (n, cfg.N, cfg.K))
                W = rng.integers(lo, hi, (n, cfg.K, cfg.N))
            else:
                if cfg.N == 4 and cfg.K == 4:
                    A, W = real_tiles(cfg, n, rng)
                else:
                    # re-tile the real data for this array size
                    m = nn.build(0)
                    l1 = nn.TiledLayer(cfg, m.W1)
                    A_, W_, _ = l1.requests(m.Xq.astype(np.int64)[: (360 // cfg.N) * cfg.N])
                    idx = rng.choice(len(A_), n, replace=False)
                    A, W = A_[idx], W_[idx]
            plan = Plan(cfg)
            r = run_plan(sim, plan, A, W)
            np.savez_compressed(f, grid=r["grid"], outcomes=r["outcomes"], A=A, W=W,
                                cfg=np.array([cfg.N, cfg.K, cfg.DW, cfg.AW, cfg.CHK, cfg.WM, cfg.HC, cfg.RC]),
                                site_class=np.array([cfg.decode(int(s))[0] for s in range(cfg.nsites)]),
                                site_reg=np.array([cfg.decode(int(s))[1] for s in range(cfg.nsites)]),
                                site_bit=np.array([cfg.decode(int(s))[2] for s in range(cfg.nsites)]))
            info[f"{cfg.tag()}_{dist}"] = {"n_data": int(n), "n_fault_points": int(len(r["grid"])),
                                            "sims": int(n * len(r["grid"])), "seconds": round(time.time() - t0, 1)}
            print(f"{cfg.tag():34s} {dist:8s} data={n:4d} grid={len(r['grid']):6d} sims={n*len(r['grid']):9d}  {time.time()-t0:6.1f}s", flush=True)
    manifest({"tile": {"seed": SEED, "files": info}})


def ai_campaigns(quick: bool):
    rng = np.random.default_rng(SEED + 1)
    (OUT / "ai").mkdir(parents=True, exist_ok=True)
    model = nn.build(0)
    ref = nn.reference_logits(model, model.Xq)
    ref_pred = ref.argmax(1)
    n_trans = 300 if quick else 4000
    n_perm = 40 if quick else 400
    info = {"float_acc": model.float_acc, "int8_acc": float((ref_pred == model.y).mean()), "n_test": int(len(model.y))}
    for cfg in (Cfg(4, 4, 8, 32, 0, 0), Cfg(4, 4, 8, 32, 1, 0), Cfg(4, 4, 8, 32, 2, 0)):
        sim = Sim(cfg)
        l1, l2 = nn.TiledLayer(cfg, model.W1), nn.TiledLayer(cfg, model.W2)
        per_group = l1.nj * l1.nk + l2.nj * l2.nk
        ngroups = len(model.y) // cfg.N
        # ---- transient: one bit flip, in one tile execution of one group ----
        rows = []
        t0 = time.time()
        for i in range(n_trans):
            site = int(rng.integers(0, cfg.nsites))
            cyc = int(rng.integers(0, cfg.T + 1))
            g = int(rng.integers(0, ngroups))
            e = int(rng.integers(0, per_group))
            sl = slice(g * cfg.N, (g + 1) * cfg.N)
            lg, al, hg, (t1, t2) = nn.infer(sim, cfg, model, model.Xq[sl].astype(np.int64), l1, l2, MODE_FLIP, site, cyc, e)
            tile = int((t1 if e < l1.nj * l1.nk else t2)[e if e < l1.nj * l1.nk else e - l1.nj * l1.nk])
            flips = int((lg.argmax(1) != ref_pred[sl]).sum())
            c_, reg, bit = cfg.decode(site)
            rows.append((i, site, c_, reg, bit, cyc, g, e, tile, flips, int(al[0]), int(hg[0]),
                         int(np.abs(lg - ref[sl]).max())))
        hdr = "id,site,cls,reg,bit,cycle,group,exec,tile_outcome,top1_flips,alarm,hang,max_logit_err"
        np.savetxt(OUT / "ai" / f"transient_{cfg.tag()}.csv", np.array(rows, dtype=object), fmt="%s", delimiter=",", header=hdr, comments="")
        print(f"AI transient {cfg.tag()}: {n_trans} faults, {time.time()-t0:.1f}s", flush=True)
        # ---- permanent: stuck-at on one site for the whole test set ----
        rows = []
        t0 = time.time()
        for i in range(n_perm):
            mode = MODE_SA0 if i % 2 == 0 else MODE_SA1
            site = int(rng.integers(0, cfg.nsites))
            lg, al, hg, _ = nn.infer(sim, cfg, model, model.Xq.astype(np.int64), l1, l2, mode, site, 0, None)
            pred = lg.argmax(1)
            flip = pred != ref_pred
            alarm_img = np.repeat(al, cfg.N)[: len(pred)]
            hang_img = np.repeat(hg, cfg.N)[: len(pred)]
            c_, reg, bit = cfg.decode(site)
            rows.append((i, mode, site, c_, reg, bit, int(flip.sum()), int((flip & ~alarm_img & ~hang_img).sum()),
                         int(alarm_img.sum()), int(hang_img.sum()), int((pred == model.y).sum())))
        hdr = "id,mode,site,cls,reg,bit,top1_flips,top1_flips_undetected,images_alarmed,images_hung,correct"
        np.savetxt(OUT / "ai" / f"permanent_{cfg.tag()}.csv", np.array(rows, dtype=object), fmt="%s", delimiter=",", header=hdr, comments="")
        print(f"AI permanent {cfg.tag()}: {n_perm} faults x {len(model.y)} images, {time.time()-t0:.1f}s", flush=True)
    info.update({"seed": SEED + 1, "n_transient": n_trans, "n_permanent": n_perm})
    manifest({"ai": info})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["tile", "ai"])
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    (tile_campaigns if a.what == "tile" else ai_campaigns)(a.quick)
