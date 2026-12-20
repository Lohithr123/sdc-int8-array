"""The independent Python twin and the Verilator build of the RTL must agree on every fault point."""
import numpy as np
import pytest

from sdcbench.config import Cfg
from sdcbench.model import run_tile
from conftest import rand_data

EXHAUSTIVE = [Cfg(2, 2, 2, 4, 1, 0), Cfg(2, 2, 2, 4, 2, 1), Cfg(2, 3, 3, 6, 2, 0), Cfg(3, 2, 2, 4, 1, 1),
              Cfg(3, 2, 2, 5, 1, 2), Cfg(3, 2, 2, 5, 1, 3), Cfg(3, 2, 2, 5, 1, 4),
              Cfg(3, 2, 2, 5, 3, 3), Cfg(3, 2, 2, 5, 3, 4), Cfg(2, 2, 2, 4, 1, 0, 1), Cfg(3, 2, 2, 5, 3, 4, 1),
              Cfg(2, 2, 2, 4, 2, 0, 1, 1), Cfg(3, 2, 2, 5, 3, 4, 1, 1)]
SAMPLED = [Cfg(4, 4, 8, 32, 0, 0), Cfg(4, 4, 8, 32, 1, 0), Cfg(4, 4, 8, 32, 2, 1), Cfg(3, 5, 4, 8, 2, 0),
           Cfg(4, 4, 8, 32, 1, 2), Cfg(4, 4, 8, 32, 1, 3), Cfg(4, 4, 8, 32, 1, 4),
           Cfg(4, 4, 8, 32, 3, 3), Cfg(4, 4, 8, 32, 3, 4), Cfg(4, 4, 8, 32, 1, 0, 1), Cfg(4, 4, 8, 32, 2, 0, 1),
           Cfg(4, 4, 8, 32, 3, 4, 1, 1), Cfg(4, 4, 8, 32, 1, 0, 0, 1)]


def compare(cfg, sim, A, W, mode, site, cyc):
    out = sim.run(sim.make_requests(A, W, mode, site, cyc))
    bad = []
    for m in range(len(A)):
        d, al, C, cd = run_tile(cfg, A[m], W[m], int(mode[m]), int(site[m]), int(cyc[m]))
        o = out[m]
        same = o[0] == d and o[2] == cd and (d == 0 or (o[1] == al and (o[3:].reshape(cfg.N, cfg.N) == np.array(C)).all()))
        if not same:
            bad.append((m, int(mode[m]), cfg.decode(int(site[m])), int(cyc[m])))
    return bad


@pytest.mark.parametrize("cfg", EXHAUSTIVE, ids=lambda c: c.tag())
def test_every_site_mode_cycle(cfg, sim_for):
    sim = sim_for(cfg)
    A, W = rand_data(cfg, 2, 11)
    pts = [(mo, s, c) for mo in (0, 1, 2) for s in range(cfg.nsites) for c in (range(cfg.T + 1) if mo == 0 else [0])]
    mode, site, cyc = (np.array(x) for x in zip(*pts))
    for d in range(len(A)):
        n = len(pts)
        bad = compare(cfg, sim, np.repeat(A[d:d + 1], n, 0), np.repeat(W[d:d + 1], n, 0), mode, site, cyc)
        assert not bad, bad[:5]


@pytest.mark.parametrize("cfg", SAMPLED, ids=lambda c: c.tag())
def test_random_faults(cfg, sim_for):
    sim = sim_for(cfg)
    rng = np.random.default_rng(3)
    M = 4000
    A, W = rand_data(cfg, M, 4)
    bad = compare(cfg, sim, A, W, rng.integers(0, 3, M), rng.integers(0, cfg.nsites, M), rng.integers(0, cfg.T + 1, M))
    assert not bad, bad[:5]
