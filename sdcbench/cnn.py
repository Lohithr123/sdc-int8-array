"""A small INT8 CNN on Fashion-MNIST, executed layer by layer as tiled matrix products on sdc_tile.

    conv 5x5, 1 -> 8, ReLU, max-pool 2  ->  conv 5x5, 8 -> 16, ReLU, max-pool 2  ->  dense 256 -> 10

Trained in float32 with plain numpy (no deep-learning framework is needed), then quantised post-training:
per-tensor symmetric INT8 weights, inputs in [0, 127], INT32 accumulation, biases in accumulator units, and a
right shift after each ReLU that requantises activations to [0, 127]. The integer forward pass here is the
reference; tools/get_fashion_mnist.sh fetches the data from Zalando's repository and checks its SHA-256.

Convolutions are matrix products through im2col: rows are output positions (one image at a time), columns are
the (kh, kw, c_in) patch, so every row of a tile belongs to one image. The dense layer's rows are images.
"""
from __future__ import annotations

import gzip
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SDC_DATA", ROOT / "data" / "fashion"))
MODEL = ROOT / "results" / "cnn" / "model.npz"


# ---------------------------------------------------------------- data
def _idx(path: Path) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        raw = f.read()
    ndim = raw[3]
    dims = [int.from_bytes(raw[4 + 4 * i: 8 + 4 * i], "big") for i in range(ndim)]
    return np.frombuffer(raw, dtype=np.uint8, offset=4 + 4 * ndim).reshape(dims)


def load():
    """(Xtr, ytr, Xte, yte); X as float32 in [0, 1], shape (n, 28, 28, 1)."""
    f = lambda n: _idx(DATA / f"{n}.gz")
    Xtr = f("train-images-idx3-ubyte").astype(np.float32)[..., None] / 255.0
    Xte = f("t10k-images-idx3-ubyte").astype(np.float32)[..., None] / 255.0
    return Xtr, f("train-labels-idx1-ubyte").astype(np.int64), Xte, f("t10k-labels-idx1-ubyte").astype(np.int64)


# ---------------------------------------------------------------- layers
def im2col(x: np.ndarray, k: int = 5) -> np.ndarray:
    """x (B, H, W, C) -> (B*(H-k+1)*(W-k+1), k*k*C), patch order (kh, kw, c)."""
    B, H, W, C = x.shape
    p = np.lib.stride_tricks.sliding_window_view(x, (k, k), axis=(1, 2))      # (B, oh, ow, C, k, k)
    return p.transpose(0, 1, 2, 4, 5, 3).reshape(B * (H - k + 1) * (W - k + 1), k * k * C)


def pool2(x: np.ndarray) -> np.ndarray:
    B, H, W, C = x.shape
    return x.reshape(B, H // 2, 2, W // 2, 2, C).max(axis=(2, 4))


# ---------------------------------------------------------------- float training
def train(seed: int = 0, epochs: int = 10, batch: int = 128, lr: float = 2e-3, log=print):
    rng = np.random.default_rng(seed)
    Xtr, ytr, Xte, yte = load()
    he = lambda fan_in, shape: (rng.standard_normal(shape) * np.sqrt(2.0 / fan_in)).astype(np.float32)
    P = {"W1": he(25, (25, 8)), "b1": np.zeros(8, np.float32),
         "W2": he(200, (200, 16)), "b2": np.zeros(16, np.float32),
         "W3": he(256, (256, 10)), "b3": np.zeros(10, np.float32)}
    m = {k: np.zeros_like(v) for k, v in P.items()}
    v = {k: np.zeros_like(v) for k, v in P.items()}
    t = 0
    for ep in range(epochs):
        order = rng.permutation(len(Xtr))
        loss_sum = 0.0
        for s in range(0, len(order), batch):
            idx = order[s:s + batch]
            x, y = Xtr[idx], ytr[idx]
            B = len(idx)
            c1 = im2col(x)                                     # (B*576, 25)
            z1 = (c1 @ P["W1"] + P["b1"]).reshape(B, 24, 24, 8)
            a1 = np.maximum(z1, 0)
            p1 = pool2(a1)                                     # (B, 12, 12, 8)
            c2 = im2col(p1)                                    # (B*64, 200)
            z2 = (c2 @ P["W2"] + P["b2"]).reshape(B, 8, 8, 16)
            a2 = np.maximum(z2, 0)
            p2 = pool2(a2)                                     # (B, 4, 4, 16)
            f = p2.reshape(B, 256)
            lg = f @ P["W3"] + P["b3"]
            lg = lg - lg.max(1, keepdims=True)
            pr = np.exp(lg)
            pr /= pr.sum(1, keepdims=True)
            loss_sum += -np.log(pr[np.arange(B), y] + 1e-12).sum()
            d = pr
            d[np.arange(B), y] -= 1
            d /= B
            G = {"W3": f.T @ d, "b3": d.sum(0)}
            dp2 = (d @ P["W3"].T).reshape(B, 4, 4, 16)
            m2 = (a2 == np.repeat(np.repeat(p2, 2, 1), 2, 2))
            dz2 = np.repeat(np.repeat(dp2, 2, 1), 2, 2) * m2 * (z2 > 0)
            dz2f = dz2.reshape(-1, 16)
            G["W2"], G["b2"] = c2.T @ dz2f, dz2f.sum(0)
            dc2 = (dz2f @ P["W2"].T).reshape(B, 8, 8, 5, 5, 8)
            dp1 = np.zeros((B, 12, 12, 8), np.float32)
            for kh in range(5):
                for kw in range(5):
                    dp1[:, kh:kh + 8, kw:kw + 8, :] += dc2[:, :, :, kh, kw, :]
            m1 = (a1 == np.repeat(np.repeat(p1, 2, 1), 2, 2))
            dz1 = np.repeat(np.repeat(dp1, 2, 1), 2, 2) * m1 * (z1 > 0)
            dz1f = dz1.reshape(-1, 8)
            G["W1"], G["b1"] = c1.T @ dz1f, dz1f.sum(0)
            t += 1
            for k in P:                                        # Adam
                m[k] = 0.9 * m[k] + 0.1 * G[k]
                v[k] = 0.999 * v[k] + 0.001 * G[k] ** 2
                P[k] -= lr * (0.5 if ep >= epochs - 3 else 1.0) * (m[k] / (1 - 0.9 ** t)) / (np.sqrt(v[k] / (1 - 0.999 ** t)) + 1e-8)
        acc = float((float_logits(P, Xte).argmax(1) == yte).mean())
        log(f"epoch {ep + 1}: loss {loss_sum / len(order):.4f}, float test accuracy {acc:.4f}")
    return P, acc


def float_logits(P, X, chunk=1000):
    out = []
    for s in range(0, len(X), chunk):
        x = X[s:s + chunk]
        B = len(x)
        p1 = pool2(np.maximum((im2col(x) @ P["W1"] + P["b1"]).reshape(B, 24, 24, 8), 0))
        p2 = pool2(np.maximum((im2col(p1) @ P["W2"] + P["b2"]).reshape(B, 8, 8, 16), 0))
        out.append(p2.reshape(B, 256) @ P["W3"] + P["b3"])
    return np.concatenate(out)


# ---------------------------------------------------------------- INT8 model
@dataclass
class QCnn:
    W1: np.ndarray   # (25, 8)   int8
    b1: np.ndarray   # (8,)      int64, accumulator units
    s1: int          # requantising right shift after layer 1
    W2: np.ndarray   # (200, 16) int8
    b2: np.ndarray
    s2: int
    W3: np.ndarray   # (256, 10) int8
    b3: np.ndarray
    float_acc: float
    int8_acc: float


def quantise(P, float_acc: float, Xcal: np.ndarray, Xte: np.ndarray, yte: np.ndarray) -> QCnn:
    qw = lambda W: (np.clip(np.round(W / (np.abs(W).max() / 127.0)), -127, 127).astype(np.int8), np.abs(W).max() / 127.0)
    W1q, sw1 = qw(P["W1"])
    W2q, sw2 = qw(P["W2"])
    W3q, sw3 = qw(P["W3"])
    sx = 1.0 / 127.0                                           # input scale: pixel = q / 127
    b1q = np.round(P["b1"] / (sx * sw1)).astype(np.int64)
    xq = qinput(Xcal)
    a1 = np.maximum(im2col(xq) @ W1q.astype(np.int64) + b1q, 0)
    s1 = max(0, int(np.ceil(np.log2(max(np.percentile(a1, 99.99), 1) / 127.0))))
    sa1 = sx * sw1 * 2 ** s1
    b2q = np.round(P["b2"] / (sa1 * sw2)).astype(np.int64)
    p1 = pool2(np.clip(a1 >> s1, 0, 127).reshape(len(Xcal), 24, 24, 8))
    a2 = np.maximum(im2col(p1) @ W2q.astype(np.int64) + b2q, 0)
    s2 = max(0, int(np.ceil(np.log2(max(np.percentile(a2, 99.99), 1) / 127.0))))
    sa2 = sa1 * sw2 * 2 ** s2
    b3q = np.round(P["b3"] / (sa2 * sw3)).astype(np.int64)
    q = QCnn(W1q, b1q, s1, W2q, b2q, s2, W3q, b3q, float_acc, 0.0)
    q.int8_acc = float((logits(q, qinput(Xte)).argmax(1) == yte).mean())
    return q


def qinput(X: np.ndarray) -> np.ndarray:
    return np.round(X * 127).astype(np.int64)                  # (n, 28, 28, 1) in [0, 127]


# integer forward pass, split at the three matrix products so a faulty product can be substituted
def layer_inputs_1(xq):                 # -> im2col rows of conv 1
    return im2col(xq)


def after_1(q: QCnn, Y1, B):            # Y1: conv-1 products (B*576, 8) without bias -> conv-2 im2col rows
    a1 = np.clip(np.maximum(Y1 + q.b1, 0) >> q.s1, 0, 127).reshape(B, 24, 24, 8)
    return im2col(pool2(a1))


def after_2(q: QCnn, Y2, B):            # -> dense-layer input (B, 256)
    a2 = np.clip(np.maximum(Y2 + q.b2, 0) >> q.s2, 0, 127).reshape(B, 8, 8, 16)
    return pool2(a2).reshape(B, 256)


def after_3(q: QCnn, Y3):
    return Y3 + q.b3


def logits(q: QCnn, xq, chunk=1000):
    out = []
    W = [w.astype(np.int64) for w in (q.W1, q.W2, q.W3)]
    for s in range(0, len(xq), chunk):
        x = xq[s:s + chunk]
        B = len(x)
        X2 = after_1(q, layer_inputs_1(x) @ W[0], B)
        X3 = after_2(q, X2 @ W[1], B)
        out.append(after_3(q, X3 @ W[2]))
    return np.concatenate(out)


def save(q: QCnn, path: Path = MODEL):
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, W1=q.W1, b1=q.b1, s1=q.s1, W2=q.W2, b2=q.b2, s2=q.s2, W3=q.W3, b3=q.b3,
             float_acc=q.float_acc, int8_acc=q.int8_acc)


def load_model(path: Path = MODEL) -> QCnn:
    z = np.load(path)
    return QCnn(z["W1"], z["b1"], int(z["s1"]), z["W2"], z["b2"], int(z["s2"]), z["W3"], z["b3"],
                float(z["float_acc"]), float(z["int8_acc"]))


def build(seed: int = 0, log=print) -> QCnn:
    P, facc = train(seed, log=log)
    Xtr, ytr, Xte, yte = load()
    q = quantise(P, facc, Xtr[:2000], Xte, yte)
    log(f"INT8 test accuracy {q.int8_acc:.4f} (float {facc:.4f}); shifts {q.s1}, {q.s2}")
    save(q)
    return q


if __name__ == "__main__":
    build()
