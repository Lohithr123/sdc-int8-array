"""A small INT8 MLP (64 -> 32 -> 10, sklearn `digits`) executed tile by tile on the sdc_tile RTL.

Purpose: connect tile-level fault outcomes to an application-level metric (top-1 label flips).
Everything is deterministic given the seed.  The MLP is deliberately tiny: it is a test vehicle for
the measurement method, not a claim about any production model.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .campaign import classify
from .config import Cfg
from .model import golden


@dataclass
class QMlp:
    W1: np.ndarray        # (64, 32) int8
    b1: np.ndarray        # (32,) int64, in accumulator units
    sh: int               # right shift that requantises layer-1 output to [0, 127]
    W2: np.ndarray        # (32, 10) int8
    b2: np.ndarray        # (10,) int64
    Xq: np.ndarray        # (n, 64) int8  test inputs
    y: np.ndarray         # (n,) labels
    float_acc: float      # accuracy of the float network (reference only)


def build(seed: int = 0, n_test: int = 360) -> QMlp:
    from sklearn.datasets import load_digits
    from sklearn.neural_network import MLPClassifier
    from sklearn.model_selection import train_test_split
    d = load_digits()
    Xtr, Xte, ytr, yte = train_test_split(d.data, d.target, test_size=n_test, random_state=seed, stratify=d.target)
    clf = MLPClassifier((32,), activation="relu", max_iter=600, random_state=seed).fit(Xtr, ytr)
    W1, W2 = clf.coefs_
    b1, b2 = clf.intercepts_
    s1 = np.abs(W1).max() / 127.0
    s2 = np.abs(W2).max() / 127.0
    W1q = np.clip(np.round(W1 / s1), -128, 127).astype(np.int8)
    W2q = np.clip(np.round(W2 / s2), -128, 127).astype(np.int8)
    xq = lambda X: np.round(X * 7).astype(np.int64)            # pixels 0..16 -> 0..112
    b1q = np.round(b1 * 7 / s1).astype(np.int64)
    pre = np.maximum(xq(Xtr) @ W1q.astype(np.int64) + b1q, 0)
    sh = max(0, int(np.ceil(np.log2(max(pre.max(), 1) / 127.0))))
    s_h = s1 * (2 ** sh) / 7.0
    b2q = np.round(b2 / (s_h * s2)).astype(np.int64)
    return QMlp(W1q, b1q, sh, W2q, b2q, xq(Xte).astype(np.int8), yte, float(clf.score(Xte, yte)))


def reference_logits(m: QMlp, X: np.ndarray) -> np.ndarray:
    h = np.clip(np.maximum(X.astype(np.int64) @ m.W1.astype(np.int64) + m.b1, 0) >> m.sh, 0, 127)
    return h @ m.W2.astype(np.int64) + m.b2


def _pad(x: np.ndarray, rows: int, cols: int) -> np.ndarray:
    out = np.zeros((rows, cols), dtype=np.int64)
    out[:x.shape[0], :x.shape[1]] = x
    return out


class TiledLayer:
    """Y = X @ W computed as a grid of N x K by K x N tile executions; the array is reused for every tile."""

    def __init__(self, cfg: Cfg, W: np.ndarray):
        self.cfg = cfg
        self.kin, self.nout = W.shape
        self.kp = -(-self.kin // cfg.K) * cfg.K
        self.np_ = -(-self.nout // cfg.N) * cfg.N
        self.Wp = _pad(W, self.kp, self.np_)
        self.nk, self.nj = self.kp // cfg.K, self.np_ // cfg.N

    def requests(self, X: np.ndarray):
        """X: (M, kin) with M a multiple of N.  Returns A (G*nj*nk, N, K), W (.., K, N) and index (group, j, k)."""
        c = self.cfg
        M = X.shape[0]
        assert M % c.N == 0
        Xp = _pad(X, M, self.kp)
        G = M // c.N
        A = Xp.reshape(G, c.N, self.nk, c.K).transpose(0, 2, 1, 3)                    # (G, nk, N, K)
        Wt = self.Wp.reshape(self.nk, c.K, self.nj, c.N).transpose(2, 0, 1, 3)         # (nj, nk, K, N)
        Aall = np.broadcast_to(A[:, None], (G, self.nj, self.nk, c.N, c.K))
        Wall = np.broadcast_to(Wt[None], (G, self.nj, self.nk, c.K, c.N))
        return Aall.reshape(-1, c.N, c.K), Wall.reshape(-1, c.K, c.N), (G, self.nj, self.nk)

    def n_exec(self, M: int) -> int:
        return (M // self.cfg.N) * self.nj * self.nk

    def assemble(self, C: np.ndarray, shape, M: int) -> np.ndarray:
        """C: (G*nj*nk, N, N) partial products -> (M, nout) by summing the k chunks in int64."""
        G, nj, nk = shape
        c = self.cfg
        Cs = C.reshape(G, nj, nk, c.N, c.N).sum(axis=2)                                # (G, nj, N, N)
        Y = Cs.transpose(0, 2, 1, 3).reshape(G * c.N, nj * c.N)
        return Y[:M, :self.nout]


def run_layer(sim, layer: TiledLayer, X: np.ndarray, mode=-1, site=0, cycle=0, only_exec=None):
    """Execute a layer on the RTL.  mode/site/cycle: scalar fault applied to every tile execution, or, when
    only_exec is given, to that single tile execution (a transient fault hits one execution only).
    Returns (Y, alarm_per_group (G,), hang_per_group (G,), tile_outcome (n_exec,))."""
    cfg = layer.cfg
    A, W, shape = layer.requests(X)
    n = len(A)
    modes = np.full(n, -1, dtype=np.int32)
    if only_exec is None:
        modes[:] = mode
    else:
        modes[only_exec] = mode
    out = sim.run(sim.make_requests(A, W, modes, site, cycle))
    C = out[:, 3:].reshape(n, cfg.N, cfg.N).astype(np.int64)
    gold = np.stack([golden(cfg, A[i], W[i]) for i in range(n)]) if n <= 64 else _golden_batch(cfg, A, W)
    tile = classify(out[:, 0], out[:, 1], C, gold)
    Y = layer.assemble(np.where(out[:, [0]][:, :, None] == 1, C, 0), shape, X.shape[0])
    G, nj, nk = shape
    alarm = (out[:, 1].reshape(G, nj * nk) == 1).any(axis=1)
    hang = (out[:, 0].reshape(G, nj * nk) == 0).any(axis=1)
    return Y, alarm, hang, tile


def _golden_batch(cfg: Cfg, A: np.ndarray, W: np.ndarray) -> np.ndarray:
    C = np.einsum("gnk,gkm->gnm", A.astype(np.int64), W.astype(np.int64))
    m = 1 << cfg.AW
    C = ((C % m) + m) % m
    return np.where(C >= m // 2, C - m, C)


def infer(sim, cfg: Cfg, model: QMlp, X: np.ndarray, l1: TiledLayer, l2: TiledLayer, mode=-1, site=0, cycle=0,
          only_exec=None):
    """Full forward pass on the tile RTL.  `only_exec` indexes tile executions over layer 1 then layer 2.
    Returns logits (M, 10), alarm per group (any tile of either layer), hang per group, tile outcomes."""
    n1 = l1.n_exec(X.shape[0])
    e1 = e2 = None
    if only_exec is not None:
        e1 = only_exec if only_exec < n1 else None
        e2 = only_exec - n1 if only_exec >= n1 else None
    skip1 = (only_exec is not None and e1 is None)
    skip2 = (only_exec is not None and e2 is None)
    Y1, al1, hg1, t1 = run_layer(sim, l1, X, -1 if skip1 else mode, site, cycle, e1)
    h = np.clip(np.maximum(Y1 + model.b1, 0) >> model.sh, 0, 127)
    Y2, al2, hg2, t2 = run_layer(sim, l2, h, -1 if skip2 else mode, site, cycle, e2)
    return Y2 + model.b2, al1 | al2, hg1 | hg2, (t1, t2)
