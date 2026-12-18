#!/usr/bin/env python3
"""Solver-independent check of the formal verdicts on the tiny config.

For N=2, K=2, DW=2, AW=4 every (A, W) pair (2^16) is run through the Verilator build of the RTL for every
fault point of every class/window.  A formal cell is consistent iff
      PASS  <=>  zero silent corruptions (safety)  /  zero hangs (liveness)
      FAIL  <=>  at least one.
Writes results/formal/exhaustive.json and exits non-zero on any disagreement with results.jsonl.
"""
import itertools
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sdcbench.campaign import HANG, SDC, classify  # noqa: E402
from sdcbench.config import CLASSES, Cfg  # noqa: E402
from sdcbench.model import golden  # noqa: E402
from sdcbench.sim import Sim  # noqa: E402

N, K, DW, AW = 2, 2, 2, 4


def all_pairs():
    vals = range(-(2 ** (DW - 1)), 2 ** (DW - 1))
    A = np.array(list(itertools.product(vals, repeat=N * K))).reshape(-1, N, K)
    W = np.array(list(itertools.product(vals, repeat=K * N))).reshape(-1, K, N)
    ia, iw = np.meshgrid(np.arange(len(A)), np.arange(len(W)), indexing="ij")
    return A[ia.ravel()], W[iw.ravel()]


def main():
    A, W = all_pairs()
    M = len(A)
    out = {}
    formal = {}
    fpath = ROOT / "results" / "formal" / "results.jsonl"
    if fpath.exists():
        for l in fpath.read_text().splitlines():
            r = json.loads(l)
            if (r["N"], r["K"], r["DW"], r["AW"]) == (N, K, DW, AW) and r["status"] in ("PASS", "FAIL"):
                formal[(r["CHK"], r["WM"], r["cls"], r["mode"], r["prop"])] = r["status"]
    bad = []
    for chk, wm in [(0, 0), (1, 0), (1, 1), (2, 0), (2, 1)]:
        cfg = Cfg(N, K, DW, AW, chk, wm)
        sim = Sim(cfg)
        gold = np.stack([golden(cfg, a, w) for a, w in zip(A[:1], W[:1])])  # shape probe
        # golden for all pairs, vectorised
        C = np.einsum("gnk,gkm->gnm", A.astype(np.int64), W.astype(np.int64))
        g = ((C % (1 << AW)) + (1 << AW)) % (1 << AW)
        g = np.where(g >= (1 << AW) // 2, g - (1 << AW), g)
        for cls in CLASSES:
            if chk == 0 and cls == "CHK":
                continue
            cells = {"flip": (0, range(0, cfg.T)), "flip_chk": (0, [cfg.T]), "sa0": (1, [0]), "sa1": (2, [0]), "live": (0, range(0, cfg.T + 1))}
            for name, (mode, cycles) in cells.items():
                n_sdc = n_hang = n_tot = 0
                for site in cfg.sites_of(cls):
                    for cyc in cycles:
                        res = sim.run(sim.make_requests(A, W, mode, site, cyc))
                        o = classify(res[:, 0], res[:, 1], res[:, 3:].reshape(M, N, N), g)
                        n_sdc += int((o == SDC).sum())
                        n_hang += int((o == HANG).sum())
                        n_tot += M
                key = f"CHK{chk}_WM{wm}_{cls}_{name}"
                prop = 1 if name == "live" else 0
                fkey = (chk, wm, cls, "flip" if name == "live" else name, prop)
                verdict_ex = ("FAIL" if (n_hang if prop else n_sdc) else "PASS")
                out[key] = {"sdc": n_sdc, "hang": n_hang, "points": n_tot, "exhaustive": verdict_ex, "formal": formal.get(fkey)}
                if fkey in formal and formal[fkey] != verdict_ex:
                    bad.append(key)
                print(f"{key:28s} sdc={n_sdc:9d} hang={n_hang:9d} exhaustive={verdict_ex} formal={formal.get(fkey)}", flush=True)
    (ROOT / "results" / "formal").mkdir(parents=True, exist_ok=True)
    (ROOT / "results" / "formal" / "exhaustive.json").write_text(json.dumps({"config": [N, K, DW, AW], "pairs": M, "cells": out, "disagreements": bad}, indent=1))
    print("disagreements:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
