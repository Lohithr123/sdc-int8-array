import numpy as np
import pytest

from sdcbench.config import CLASSES, Cfg
from sdcbench.model import run_tile
from conftest import rand_data

CFGS = [Cfg(2, 2, 2, 4, 0, 0), Cfg(2, 2, 4, 8, 1, 0), Cfg(3, 3, 4, 8, 2, 1), Cfg(4, 4, 8, 32, 2, 0), Cfg(4, 8, 8, 32, 1, 1),
        Cfg(3, 2, 2, 5, 1, 2), Cfg(4, 4, 8, 32, 1, 3), Cfg(3, 4, 2, 7, 1, 4),
        Cfg(3, 2, 2, 5, 3, 3), Cfg(4, 4, 8, 32, 3, 4), Cfg(2, 2, 2, 4, 0, 0, 1), Cfg(4, 4, 8, 32, 3, 4, 1),
        Cfg(4, 4, 8, 32, 3, 4, 1, 1)]


@pytest.mark.parametrize("cfg", CFGS, ids=lambda c: c.tag())
def test_classes_partition_sites(cfg):
    seen = set()
    for cls in CLASSES:
        r = cfg.sites_of(cls)
        assert len(r) == cfg.sizes[cls]
        for s in r:
            assert s not in seen
            seen.add(s)
            assert cfg.decode(s)[0] == cls
    assert seen == set(range(cfg.nsites))


@pytest.mark.parametrize("cfg", CFGS[:4] + CFGS[5:], ids=lambda c: c.tag())
def test_site_index_just_past_the_end_is_not_a_site(cfg, sim_for):
    """RTL and model must agree that nsites.. nsites+3 select nothing (pins down NSITES in the RTL)."""
    sim = sim_for(cfg)
    A, W = rand_data(cfg, 8, 1)
    for extra in range(4):
        for mode in (0, 1, 2):
            for cyc in range(cfg.T + 1):
                site = cfg.nsites + extra
                out = sim.run(sim.make_requests(A, W, mode, site, cyc))
                ref = sim.run(sim.make_requests(A, W, -1, 0, 0))
                assert (out == ref).all(), (cfg.tag(), site, mode, cyc)
                d, al, C, _ = run_tile(cfg, A[0], W[0], mode, site, cyc)
                assert (np.array(C) == ref[0, 3:].reshape(cfg.N, cfg.N)).all()
