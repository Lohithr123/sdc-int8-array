"""The network-level campaign's shortcut (one faulty tile through the RTL, the rest exact) must equal running every
tile of the network through the RTL. Uses the committed INT8 model and random images, so no dataset is needed."""
import numpy as np
import pytest

from sdcbench import cnn
from sdcbench.campaign import SDC
from sdcbench.cnn_campaign import Net, transient
from sdcbench.config import Cfg, MODE_FLIP
from sdcbench.nn import TiledLayer, run_layer


def full_rtl_logits(sim, net, cfg, b, layer, exec_in_layer, site, cyc):
    TL = [TiledLayer(cfg, w) for w in net.W]
    X = net.batch_inputs(0, b)
    for L in range(3):
        e = exec_in_layer if L == layer else None
        Y, _, _, _ = run_layer(sim, TL[L], X, MODE_FLIP if L == layer else -1, site, cyc, e)
        X = cnn.after_1(net.q, Y, 4) if L == 0 else cnn.after_2(net.q, Y, 4) if L == 1 else Y
    return cnn.after_3(net.q, X)


@pytest.mark.parametrize("chk,wm", [(0, 0), (1, 0)])
def test_single_tile_substitution_equals_full_rtl_network(chk, wm, sim_for):
    rng = np.random.default_rng(3)
    xq = rng.integers(0, 128, (8, 28, 28, 1))
    net = Net(8, xq, np.zeros(8, np.int64))
    cfg = Cfg(4, 4, 8, 32, chk, wm)
    sim = sim_for(cfg)
    r = transient(net, cfg, 400, 400, np.random.default_rng(5), keep_logits=True)
    TL = [TiledLayer(cfg, w) for w in net.W]
    per = [(4 * net.rows[i] // cfg.N) * TL[i].nj * TL[i].nk for i in range(3)]
    cum = np.cumsum([0] + per)
    rng2 = np.random.default_rng(5)                      # replay the same draws as transient()
    b = rng2.integers(0, net.nb, 400)
    e = rng2.integers(0, cum[-1], 400)
    checked = reached = 0
    for i in np.nonzero(r["outcome"] == SDC)[0][:12]:
        L = int(r["layer"][i])
        lg = full_rtl_logits(sim, net, cfg, int(b[i]), L, int(e[i] - cum[L]), int(r["site"][i]), int(r["cycle"][i]))
        assert (lg == r["logits"][int(i)]).all(), i                 # identical integer logits
        reached += int(not (lg == net.ref[b[i] * 4:(b[i] + 1) * 4]).all())   # the fault changed the logits
        checked += 1
    assert checked >= 3 and reached >= 1, (checked, reached)
