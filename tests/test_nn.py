import numpy as np
import pytest

from sdcbench import nn
from sdcbench.config import Cfg, MODE_FLIP, MODE_SA1


@pytest.fixture(scope="module")
def model():
    return nn.build(0)


@pytest.mark.parametrize("N,K", [(4, 4), (3, 5), (2, 8)])
def test_tiled_inference_on_rtl_equals_plain_integer_inference(N, K, model, sim_for):
    cfg = Cfg(N, K, 8, 32, 2, 0)
    sim = sim_for(cfg)
    l1, l2 = nn.TiledLayer(cfg, model.W1), nn.TiledLayer(cfg, model.W2)
    X = model.Xq[: (120 // N) * N].astype(np.int64)
    lg, alarm, hang, _ = nn.infer(sim, cfg, model, X, l1, l2)
    assert (lg == nn.reference_logits(model, X)).all()
    assert not alarm.any() and not hang.any()


def test_model_is_usable(model):
    pred = nn.reference_logits(model, model.Xq).argmax(1)
    assert (pred == model.y).mean() > 0.9


def test_transient_fault_touches_only_its_execution(model, sim_for):
    cfg = Cfg(4, 4, 8, 32, 0, 0)       # no checker: a big accumulator flip must show up in the logits
    sim = sim_for(cfg)
    l1, l2 = nn.TiledLayer(cfg, model.W1), nn.TiledLayer(cfg, model.W2)
    X = model.Xq[:4].astype(np.int64)
    ref = nn.reference_logits(model, X)
    site = cfg.offsets["ACC"] + 0 * cfg.AW + 28          # acc[0][0] bit 28, flipped in the compute window
    n1 = l1.nj * l1.nk
    lg, *_ = nn.infer(sim, cfg, model, X, l1, l2, MODE_FLIP, site, 3, only_exec=n1 + 0)   # first layer-2 tile
    assert (lg != ref).any()
    lg0, *_ = nn.infer(sim, cfg, model, X, l1, l2, MODE_FLIP, site, cfg.T, only_exec=n1 + 0)  # after the last add: still visible (no checker)
    assert (lg0 != ref).any()


def test_checker_raises_alarm_for_permanent_accumulator_fault(model, sim_for):
    cfg = Cfg(4, 4, 8, 32, 2, 0)
    sim = sim_for(cfg)
    l1, l2 = nn.TiledLayer(cfg, model.W1), nn.TiledLayer(cfg, model.W2)
    X = model.Xq[:8].astype(np.int64)
    site = cfg.offsets["ACC"] + 5 * cfg.AW + 12
    _, alarm, hang, _ = nn.infer(sim, cfg, model, X, l1, l2, MODE_SA1, site, 0)
    assert alarm.any()
