import numpy as np
import pytest

from sdcbench.config import Cfg
from sdcbench.model import golden
from conftest import rand_data

CFGS = [Cfg(2, 2, 2, 4, 0, 0), Cfg(2, 2, 4, 8, 1, 0), Cfg(3, 5, 4, 8, 2, 1), Cfg(4, 4, 8, 32, 0, 0),
        Cfg(4, 4, 8, 32, 1, 1), Cfg(4, 4, 8, 32, 2, 0), Cfg(4, 8, 8, 32, 2, 1),
        Cfg(4, 4, 8, 32, 1, 2), Cfg(4, 4, 8, 32, 1, 3), Cfg(3, 2, 2, 5, 1, 3), Cfg(8, 4, 8, 32, 1, 3),
        Cfg(4, 4, 8, 32, 1, 4), Cfg(8, 8, 8, 32, 1, 4),
        Cfg(3, 2, 2, 5, 3, 4), Cfg(4, 4, 8, 32, 3, 3), Cfg(8, 4, 8, 32, 3, 4),
        Cfg(4, 4, 8, 32, 0, 0, 1), Cfg(4, 4, 8, 32, 3, 4, 1), Cfg(4, 4, 8, 32, 3, 4, 1, 1), Cfg(8, 4, 8, 32, 2, 0, 1, 1)]


@pytest.mark.parametrize("cfg", CFGS, ids=lambda c: c.tag())
def test_matches_numpy_and_no_false_alarm(cfg, sim_for):
    sim = sim_for(cfg)
    A, W = rand_data(cfg, 3000, 5)
    lo, hi = -2 ** (cfg.DW - 1), 2 ** (cfg.DW - 1) - 1
    ext = np.stack([np.full((cfg.N, cfg.K), lo), np.full((cfg.N, cfg.K), hi)])           # extreme operands
    extw = np.stack([np.full((cfg.K, cfg.N), lo), np.full((cfg.K, cfg.N), lo)])
    A = np.concatenate([A, ext, np.zeros((1, cfg.N, cfg.K), int)])
    W = np.concatenate([W, extw, np.zeros((1, cfg.K, cfg.N), int)])
    out = sim.run(sim.make_requests(A, W))
    assert (out[:, 0] == 1).all() and (out[:, 1] == 0).all()
    assert (out[:, 2] == cfg.T + 1).all()
    for m in range(len(A)):
        assert (out[m, 3:].reshape(cfg.N, cfg.N) == golden(cfg, A[m], W[m])).all()
