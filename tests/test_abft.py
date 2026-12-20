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


@pytest.mark.parametrize("wm,w1,w2,expect", [(2, 2, -1, SDC), (3, 2, -1, DETECTED), (3, 3, -3, DETECTED),
                                             (3, -128, 127, DETECTED)])
@pytest.mark.parametrize("chk", [1, 3])
def test_power_of_two_weights_still_cancel_radix_weights_do_not(wm, w1, w2, expect, chk, sim_for):
    """Weights 2^j: an activation flip spreading to columns 1 and 2 cancels when 2*w1 + 4*w2 = 0.
    Radix weights 2^(DW*j) with a widened checker cannot cancel any single-cycle operand error."""
    N = K = 3
    A = np.array([[[0, 1, 2], [1, 2, 3], [3, 2, 1]]])
    W = np.array([[[0, w1, w2], [2, 1, 1], [1, 0, 2]]])
    cfg = Cfg(N, K, 8, 32, chk, wm)
    sim = sim_for(cfg)
    from sdcbench.campaign import classify
    from sdcbench.model import golden
    for bit in range(cfg.DW):
        site = cfg.offsets["ACT"] + (0 * N + 0) * cfg.DW + bit      # a_r[0][0], every bit
        out = sim.run(sim.make_requests(A, W, MODE_FLIP, site, 0))
        o = classify(out[:, 0], out[:, 1], out[:, 3:].reshape(1, N, N), golden(cfg, A[0], W[0])[None])
        # CHK=3 also checks the plain row sums: two downstream errors cannot cancel in both checks
        assert o[0] == (DETECTED if chk == 3 else expect), (chk, wm, bit, o)


@pytest.mark.parametrize("wm,modes", [(3, (MODE_FLIP,)), (4, (MODE_FLIP, MODE_SA0, MODE_SA1))])
@pytest.mark.parametrize("chk", [1, 3])
def test_radix_scalar_check_has_no_sdc_from_array_state_in_compute_window(wm, modes, chk, sim_for):
    cfg = Cfg(4, 4, 8, 32, chk, wm)
    sim = sim_for(cfg)
    for cls in ("ACC", "ACT", "WGT", "CHK"):
        _, o = sweep(sim, cfg, cls, modes, tuple(range(cfg.T)), n_data=60)
        assert not (o == SDC).any(), cls


@pytest.mark.parametrize("wm,expect", [(3, SDC), (4, DETECTED)])
@pytest.mark.parametrize("chk", [1, 3])
def test_stuck_activation_bit_cancels_radix_dw_but_not_wide_radix(wm, expect, chk, sim_for):
    """Hand-built (derived on paper): a_r[0][0] bit 0 stuck at 0 with row 0 of A all odd gives operand
    errors -1 in all K=4 products. Column 1 weights all -128 give +512; column 2 weights summing to 2
    give -2. Radix R = 2^DW = 256: 512*R - 2*R^2 = 0, an exact cancellation. WM=4 (R = 1024) cannot cancel."""
    N, K = 3, 4
    A = np.array([[[1, 3, 5, 7], [2, 0, 1, 4], [3, 2, 1, 0]]])
    W = np.array([[[0, -128, 1], [1, -128, 1], [2, -128, 0], [0, -128, 0]]])
    cfg = Cfg(N, K, 8, 32, chk, wm)
    sim = sim_for(cfg)
    from sdcbench.campaign import classify
    from sdcbench.model import golden
    out = sim.run(sim.make_requests(A, W, MODE_SA0, cfg.offsets["ACT"] + 0, 0))
    o = classify(out[:, 0], out[:, 1], out[:, 3:].reshape(1, N, N), golden(cfg, A[0], W[0])[None])
    # CHK=3: the row-weighted check sees the row's error sum 512 - 2 != 0
    assert o[0] == (DETECTED if chk == 3 else expect), (chk, wm, o)


@pytest.mark.parametrize("chk,wm", [(0, 0), (1, 0), (2, 0), (3, 4)])
def test_control_faults_escape_without_hardening(chk, wm, sim_for):
    """Baseline for the next test: without HC some control faults are silent or hang (chk=0: no checker at all)."""
    cfg = Cfg(4, 4, 8, 32, chk, wm)
    _, o = sweep(sim_for(cfg), cfg, "CTL", (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T + 1)), n_data=20)
    assert ((o == SDC) | (o == HANG)).any()


@pytest.mark.parametrize("chk,wm", [(0, 0), (1, 0), (2, 0), (3, 4)])
def test_hardened_sequencer_turns_every_control_fault_into_an_alarm(chk, wm, sim_for):
    """HC=1: every single flip (any cycle up to and including the check cycle) or stuck bit in either sequencer copy
    or in the error flag ends in BENIGN, DETECTED or FALSE_ALARM: never silent corruption, never a hang."""
    cfg = Cfg(4, 4, 8, 32, chk, wm, 1)
    _, o = sweep(sim_for(cfg), cfg, "CTL", (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T + 1)), n_data=20)
    assert not (o == SDC).any() and not (o == HANG).any()


@pytest.mark.parametrize("chk,wm", [(1, 0), (2, 0), (3, 4)])
def test_readout_check_catches_accumulator_flips_after_the_check(chk, wm, sim_for):
    """RC=1: the post-check accumulator flip that every checker misses (test_accumulator_flip_after_the_check_is_silent)
    is detected, because the comparison also drives the alarm while the result is read."""
    cfg = Cfg(4, 4, 8, 32, chk, wm, 0, 1)
    _, o = sweep(sim_for(cfg), cfg, "ACC", (MODE_FLIP,), (cfg.T,))
    assert (o == DETECTED).all()


@pytest.mark.parametrize("chk,wm", [(3, 4), (2, 0)])
def test_full_design_has_no_silent_or_hung_outcome_for_any_single_register_fault(chk, wm, sim_for):
    """Dual radix (WM=4) or row+column checker, hardened sequencer, read-out check: every single flip (at any cycle up to
    and including the check cycle) or stuck bit, in every register class, is benign, detected or a false alarm."""
    cfg = Cfg(4, 4, 8, 32, chk, wm, 1, 1)
    sim = sim_for(cfg)
    for cls in ("ACC", "ACT", "WGT", "CTL", "CHK"):
        _, o = sweep(sim, cfg, cls, (MODE_FLIP, MODE_SA0, MODE_SA1), tuple(range(cfg.T + 1)), n_data=20)
        assert not (o == SDC).any() and not (o == HANG).any(), cls
