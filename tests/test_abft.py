"""Properties the RTL must have, measured on the Verilator build (not on the Python model)."""
import numpy as np
import pytest

from sdcbench.campaign import BENIGN, DETECTED, FALSE_ALARM, HANG, SDC, Plan, run_plan
from sdcbench.config import Cfg, MODE_FLIP, MODE_SA0, MODE_SA1
from conftest import rand_data


def sweep(sim, cfg, cls, modes, cycles, n_data=40, seed=7):
    A, W = rand_data(cfg, n_data, seed)
    plan = Plan(cfg, modes=modes, flip_cycles=cycles, sites=np.array(list(cfg.sites_of(cls))))
    r = run_plan(sim, plan, A, W)
    return r["grid"], r["outcomes"]


@pytest.mark.parametrize("chk,wm", [(1, 0), (1, 1), (2, 0), (2, 1)])
def test_accumulator_flip_in_compute_window_is_always_detected(chk, wm, sim_for):
    cfg = Cfg(4, 4, 8, 32, chk, wm)
    _, o = sweep(sim_for(cfg), cfg, "ACC", (MODE_FLIP,), tuple(range(cfg.T)))
    assert (o == DETECTED).all()          # a flip persists to the check, so it is never benign and never silent


@pytest.mark.parametrize("chk", [1, 2])
def test_accumulator_flip_after_the_check_is_silent(chk, sim_for):
    cfg = Cfg(4, 4, 8, 32, chk, 0)
    _, o = sweep(sim_for(cfg), cfg, "ACC", (MODE_FLIP,), (cfg.T,))
    assert (o == SDC).all()               # the known blind spot of a one-shot check (post-check window)


def test_no_checker_means_every_visible_error_is_silent(sim_for):
    cfg = Cfg(4, 4, 8, 32, 0, 0)
    _, o = sweep(sim_for(cfg), cfg, "ACC", (MODE_FLIP,), tuple(range(cfg.T)))
    assert (o == SDC).all()


@pytest.mark.parametrize("wm", [0, 1])
def test_full_abft_has_no_sdc_from_array_or_checker_state_in_compute_window(wm, sim_for):
    cfg = Cfg(4, 4, 8, 32, 2, wm)
    sim = sim_for(cfg)
    for cls in ("ACC", "ACT", "WGT", "CHK"):
        _, o = sweep(sim, cfg, cls, (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T)))
        assert not (o == SDC).any(), cls
        assert not (o == HANG).any(), cls


def test_control_faults_are_not_covered_by_abft(sim_for):
    cfg = Cfg(4, 4, 8, 32, 2, 0)
    _, o = sweep(sim_for(cfg), cfg, "CTL", (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T + 1)))
    assert (o == SDC).any() and (o == HANG).any()


def test_checker_state_faults_only_cause_false_alarms(sim_for):
    cfg = Cfg(4, 4, 8, 32, 2, 0)
    _, o = sweep(sim_for(cfg), cfg, "CHK", (MODE_FLIP,), tuple(range(cfg.T)))
    assert set(np.unique(o)) <= {BENIGN, FALSE_ALARM}


def test_light_check_n2_has_no_sdc_in_compute_window(sim_for):
    """With N=2 every single fault confines its error to one PE, so one scalar check sees it."""
    cfg = Cfg(2, 3, 4, 8, 1, 0)
    sim = sim_for(cfg)
    for cls in ("ACC", "ACT", "WGT"):
        _, o = sweep(sim, cfg, cls, (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T)), n_data=200)
        assert not (o == SDC).any(), cls


@pytest.mark.parametrize("wm,w1,w2", [(0, 3, -3), (1, 5, -3)])
def test_light_check_blind_spot_exists_for_n3_but_full_abft_catches_it(wm, w1, w2, sim_for):
    """Hand-built case (derived on paper): an activation-register flip spreads along a row; the
    scalar check sums the spread errors with weights that can cancel, row/column checks cannot."""
    N = K = 3
    A = np.array([[[0, 1, 2], [1, 2, 3], [3, 2, 1]]])
    W = np.array([[[0, w1, w2], [2, 1, 1], [1, 0, 2]]])
    site_of = lambda cfg: cfg.offsets["ACT"] + (0 * N + 0) * cfg.DW + 0     # a_r[0][0] bit 0
    for chk, expect in ((1, SDC), (2, DETECTED)):
        cfg = Cfg(N, K, 4, 8, chk, wm)
        sim = sim_for(cfg)
        out = sim.run(sim.make_requests(A, W, MODE_FLIP, site_of(cfg), 0))
        from sdcbench.campaign import classify
        from sdcbench.model import golden
        o = classify(out[:, 0], out[:, 1], out[:, 3:].reshape(1, N, N), golden(cfg, A[0], W[0])[None])
        assert o[0] == expect, (chk, o)
