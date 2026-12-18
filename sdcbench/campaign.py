"""Outcome classification and fault-campaign driver."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import Cfg, MODE_FLIP, MODE_SA0, MODE_SA1
from .model import golden

BENIGN, DETECTED, FALSE_ALARM, SDC, HANG = 0, 1, 2, 3, 4
OUTCOMES = ("BENIGN", "DETECTED", "FALSE_ALARM", "SDC", "HANG")


def classify(done: np.ndarray, alarm: np.ndarray, C: np.ndarray, gold: np.ndarray) -> np.ndarray:
    """Vectorised outcome classification.

    done, alarm: (M,) ; C, gold: (M, N, N) signed.  A hang (done never seen within the watchdog
    window) is a detected-unrecoverable error (DUE); it is reported separately from SDC.
    """
    ok = (C == gold).reshape(len(done), -1).all(axis=1)
    out = np.empty(len(done), dtype=np.int8)
    out[:] = np.where(ok, np.where(alarm == 1, FALSE_ALARM, BENIGN), np.where(alarm == 1, DETECTED, SDC))
    out[done == 0] = HANG
    return out


def classify_scalar(cfg: Cfg, A, W, done, alarm, C) -> int:
    if not done:
        return HANG
    g = golden(cfg, A, W)
    same = (np.array(C) == g).all()
    if same:
        return FALSE_ALARM if alarm else BENIGN
    return DETECTED if alarm else SDC


@dataclass
class Plan:
    """A fault campaign: for every data sample, every (mode, site, cycle) point of the grid."""
    cfg: Cfg
    modes: tuple = (MODE_FLIP, MODE_SA0, MODE_SA1)
    flip_cycles: tuple | None = None       # default: 0..T (compute + check cycle)
    sites: np.ndarray | None = None        # default: every site

    def grid(self) -> np.ndarray:
        """(G, 3) int32: mode, site, cycle."""
        c = self.cfg
        sites = np.arange(c.nsites) if self.sites is None else np.asarray(self.sites)
        cyc = np.arange(c.T + 1) if self.flip_cycles is None else np.asarray(self.flip_cycles)
        rows = []
        for m in self.modes:
            if m == MODE_FLIP:
                s, y = np.meshgrid(sites, cyc, indexing="ij")
                rows.append(np.stack([np.full(s.size, m), s.ravel(), y.ravel()], 1))
            else:
                rows.append(np.stack([np.full(len(sites), m), sites, np.zeros(len(sites), int)], 1))
        return np.concatenate(rows).astype(np.int32)


def run_plan(sim, plan: Plan, A: np.ndarray, W: np.ndarray) -> dict:
    """Run the grid for every data sample.  Returns outcome counts shaped (n_data, G) plus the grid."""
    cfg = plan.cfg
    grid = plan.grid()
    G = len(grid)
    nd = len(A)
    outcomes = np.empty((nd, G), dtype=np.int8)
    for d in range(nd):
        req = sim.make_requests(np.broadcast_to(A[d], (G,) + A[d].shape), np.broadcast_to(W[d], (G,) + W[d].shape),
                                grid[:, 0], grid[:, 1], grid[:, 2])
        out = sim.run(req)
        gold = golden(cfg, A[d], W[d])
        C = out[:, 3:].reshape(G, cfg.N, cfg.N)
        outcomes[d] = classify(out[:, 0], out[:, 1], C, np.broadcast_to(gold, C.shape))
    return {"grid": grid, "outcomes": outcomes}
