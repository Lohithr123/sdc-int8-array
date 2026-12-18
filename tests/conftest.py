import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sdcbench.config import Cfg  # noqa: E402
from sdcbench.sim import Sim  # noqa: E402

_cache = {}


@pytest.fixture(scope="session")
def sim_for():
    """sim_for(cfg) -> Sim (built once per configuration per session)"""
    def get(cfg: Cfg) -> Sim:
        if cfg not in _cache:
            _cache[cfg] = Sim(cfg)
        return _cache[cfg]
    return get


def rand_data(cfg: Cfg, m: int, seed: int):
    import numpy as np
    rng = np.random.default_rng(seed)
    lo, hi = -2 ** (cfg.DW - 1), 2 ** (cfg.DW - 1)
    return rng.integers(lo, hi, (m, cfg.N, cfg.K)), rng.integers(lo, hi, (m, cfg.K, cfg.N))
