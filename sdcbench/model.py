"""Cycle-accurate Python twin of rtl/sdc_tile.v, including its fault-injection semantics.

Written independently of the RTL (different language, different structure). It is used
(1) as an oracle in tests against the Verilator build, and (2) where a pure-Python run
is convenient. Outcome classification lives in sdcbench/campaign.py.
"""
from __future__ import annotations

import numpy as np

from .config import Cfg, MODE_FLIP, MODE_NONE, MODE_SA0, MODE_SA1


def sx(v: int, bits: int) -> int:
    """interpret the low `bits` of v as two's complement"""
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def golden(cfg: Cfg, A, W) -> np.ndarray:
    """fault-free C = A @ W, wrapped to AW bits (signed), as int64"""
    A = np.asarray(A, dtype=np.int64)
    W = np.asarray(W, dtype=np.int64)
    C = A @ W
    m = 1 << cfg.AW
    C = ((C % m) + m) % m
    return np.where(C >= m // 2, C - m, C)


class Tile:
    """State and single-step semantics of sdc_tile."""

    def __init__(self, cfg: Cfg):
        self.c = cfg
        self.reset()

    def reset(self):
        n = self.c.N
        self.a_buf = [[0] * self.c.K for _ in range(n)]
        self.w_buf = [[0] * n for _ in range(self.c.K)]
        self.acc = [[0] * n for _ in range(n)]
        self.a_r = [[0] * n for _ in range(n)]
        self.w_r = [[0] * n for _ in range(n)]
        self.cnt = 0
        self.busy = 0
        self.done = 0
        self.p_acc = 0
        self.p2 = 0
        self.pr = [0] * n
        self.pc = [0] * n
        self.alarm_r = 0
        self.cnt2 = self.busy2 = self.done2 = self.cerr = 0

    # ---------------- combinational helpers ----------------
    def _sums(self):
        """sa[k], sw[k] from the buffers (mod 2^AW)."""
        c = self.c
        m = (1 << c.AW) - 1
        sa = [sum(c.weight(i) * self.a_buf[i][k] for i in range(c.N)) & m for k in range(c.K)]
        sw = [sum(c.weight(j) * self.w_buf[k][j] for j in range(c.N)) & m for k in range(c.K)]
        return sa, sw

    def _mismatch(self):
        c = self.c
        if c.CHK == 0:
            return 0
        m = (1 << c.AW) - 1
        acc = self.acc
        if c.CHK == 1:
            mk = (1 << c.CKW) - 1
            tot = sum(c.wv(i) * c.wv(j) * sx(acc[i][j], c.AW) for i in range(c.N) for j in range(c.N)) & mk
            return int(tot != self.p_acc)
        if c.CHK == 3:
            mk = (1 << c.CKW) - 1
            s_col = sum(c.wv(j) * sx(acc[i][j], c.AW) for i in range(c.N) for j in range(c.N)) & mk
            s_row = sum(c.wv(i) * sx(acc[i][j], c.AW) for i in range(c.N) for j in range(c.N)) & mk
            return int(s_col != self.p_acc or s_row != self.p2)
        rs = [sum(c.weight(j) * sx(acc[i][j], c.AW) for j in range(c.N)) & m for i in range(c.N)]
        cs = [sum(c.weight(i) * sx(acc[i][j], c.AW) for i in range(c.N)) & m for j in range(c.N)]
        return int(rs != self.pr or cs != self.pc)

    # ---------------- outputs (as the RTL drives them) ----------------
    @property
    def cbad(self) -> int:
        if not self.c.HC:
            return 0
        mis = (self.cnt, self.busy, self.done) != (self.cnt2, self.busy2, self.done2)
        return int(mis or self.cerr)

    @property
    def done_o(self) -> int:
        return int(self.done or self.cbad)

    @property
    def alarm_o(self) -> int:
        rc = bool(self.c.RC and self.c.CHK and self.done and self._mismatch())
        return int((self.alarm_r if self.c.CHK else 0) or rc or self.cbad)

    # ---------------- one clock edge ----------------
    def step(self, start: int, a_flat=None, w_flat=None, fi_en=0, fi_mode=0, fi_idx=0):
        """a_flat: N x K nested list, w_flat: K x N nested list, used when start is accepted."""
        c = self.c
        N, K, DW, AW, T = c.N, c.K, c.DW, c.AW, c.T
        mA = (1 << AW) - 1
        start_ok = bool(start) and not self.busy
        in_chk = bool(self.busy) and self.cnt == T
        en = bool(self.busy) and self.cnt < T
        kv = bool(self.busy) and self.cnt < K
        cnt = self.cnt

        # edge feeds
        edge_a = [self.a_buf[i][cnt - i] if (en and cnt >= i and cnt - i < K) else 0 for i in range(N)]
        edge_w = [self.w_buf[cnt - j][j] if (en and cnt >= j and cnt - j < K) else 0 for j in range(N)]

        acc_d = [[0] * N for _ in range(N)]
        a_d = [[0] * N for _ in range(N)]
        w_d = [[0] * N for _ in range(N)]
        for i in range(N):
            for j in range(N):
                ai = edge_a[i] if j == 0 else sx(self.a_r[i][j - 1], DW)
                wi = edge_w[j] if i == 0 else sx(self.w_r[i - 1][j], DW)
                if start_ok:
                    acc_d[i][j] = a_d[i][j] = w_d[i][j] = 0
                elif en:
                    acc_d[i][j] = (sx(self.acc[i][j], AW) + ai * wi) & mA
                    a_d[i][j] = ai & ((1 << DW) - 1)
                    w_d[i][j] = wi & ((1 << DW) - 1)
                else:
                    acc_d[i][j] = self.acc[i][j]
                    a_d[i][j] = self.a_r[i][j]
                    w_d[i][j] = self.w_r[i][j]

        # predictors
        p_d, p2_d, pr_d, pc_d = self.p_acc, self.p2, list(self.pr), list(self.pc)
        if c.CHK != 0:
            sa, sw = self._sums()
            if c.CHK == 1:
                CKW = c.CKW
                if start_ok:
                    p_d = 0
                elif kv:
                    s1a = sum(c.wv(i) * self.a_buf[i][cnt] for i in range(N))
                    s1w = sum(c.wv(j) * self.w_buf[cnt][j] for j in range(N))
                    p_d = (sx(self.p_acc, CKW) + sx(s1a, CKW) * sx(s1w, CKW)) & ((1 << CKW) - 1)
            elif c.CHK == 3:
                CKW, mk = c.CKW, (1 << c.CKW) - 1
                if start_ok:
                    p_d = p2_d = 0
                elif kv:
                    a0 = sum(self.a_buf[i][cnt] for i in range(N))
                    w0 = sum(self.w_buf[cnt][j] for j in range(N))
                    a1 = sum(c.wv(i) * self.a_buf[i][cnt] for i in range(N))
                    w1 = sum(c.wv(j) * self.w_buf[cnt][j] for j in range(N))
                    p_d = (sx(self.p_acc, CKW) + a0 * w1) & mk
                    p2_d = (sx(self.p2, CKW) + a1 * w0) & mk
            else:
                if start_ok:
                    pr_d = [0] * N
                    pc_d = [0] * N
                elif kv:
                    for i in range(N):
                        pr_d[i] = (sx(self.pr[i], AW) + self.a_buf[i][cnt] * sx(sw[cnt], AW)) & mA
                    for j in range(N):
                        pc_d[j] = (sx(self.pc[j], AW) + sx(sa[cnt], AW) * self.w_buf[cnt][j]) & mA

        # sequencer
        cnt_d = 0 if start_ok else ((cnt + 1) & ((1 << c.CW) - 1) if self.busy else cnt)
        busy_d = 1 if start_ok else (0 if in_chk else self.busy)
        done_d = 0 if start_ok else (1 if in_chk else self.done)
        alarm_d = 0 if start_ok else (self._mismatch() if in_chk else self.alarm_r)
        # second sequencer copy (HC=1), on its own state only
        start2 = bool(start) and not self.busy2
        in_chk2 = bool(self.busy2) and self.cnt2 == T
        cnt2_d = 0 if start2 else ((self.cnt2 + 1) & ((1 << c.CW) - 1) if self.busy2 else self.cnt2)
        busy2_d = 1 if start2 else (0 if in_chk2 else self.busy2)
        done2_d = 0 if start2 else (1 if in_chk2 else self.done2)
        cerr_d = 0 if start_ok else self.cbad

        # ---- single fault on the next-state of exactly one register bit ----
        nxt = {"acc": acc_d, "a_r": a_d, "w_r": w_d, "cnt": cnt_d, "busy": busy_d, "done": done_d,
               "p_acc": p_d, "p2_acc": p2_d, "pr": pr_d, "pc": pc_d, "alarm_r": alarm_d}
        if fi_en:
            cls, reg, bit = c.decode(fi_idx) if 0 <= fi_idx < c.nsites else (None, None, None)
            if cls is not None:
                def apply(v):
                    if fi_mode == MODE_FLIP:
                        return v ^ (1 << bit)
                    if fi_mode == MODE_SA0:
                        return v & ~(1 << bit)
                    return v | (1 << bit)
                if reg.startswith("acc["):
                    i, j = int(reg[4]), int(reg[7]); acc_d[i][j] = apply(acc_d[i][j])
                elif reg.startswith("a_r["):
                    i, j = int(reg[4]), int(reg[7]); a_d[i][j] = apply(a_d[i][j])
                elif reg.startswith("w_r["):
                    i, j = int(reg[4]), int(reg[7]); w_d[i][j] = apply(w_d[i][j])
                elif reg == "cnt":
                    cnt_d = apply(cnt_d)
                elif reg == "cnt2":
                    cnt2_d = apply(cnt2_d)
                elif reg == "busy2":
                    busy2_d = apply(busy2_d)
                elif reg == "done2":
                    done2_d = apply(done2_d)
                elif reg == "cerr":
                    cerr_d = apply(cerr_d)
                elif reg == "busy":
                    busy_d = apply(busy_d)
                elif reg == "done":
                    done_d = apply(done_d)
                elif reg == "p_acc":
                    p_d = apply(p_d)
                elif reg == "p2_acc":
                    p2_d = apply(p2_d)
                elif reg.startswith("pr_acc["):
                    pr_d[int(reg[7:-1])] = apply(pr_d[int(reg[7:-1])])
                elif reg.startswith("pc_acc["):
                    pc_d[int(reg[7:-1])] = apply(pc_d[int(reg[7:-1])])
                elif reg == "alarm_r":
                    alarm_d = apply(alarm_d)

        # ---- commit ----
        if start_ok:
            self.a_buf = [list(r) for r in a_flat]
            self.w_buf = [list(r) for r in w_flat]
        self.acc, self.a_r, self.w_r = acc_d, a_d, w_d
        self.cnt, self.busy, self.done = cnt_d & ((1 << c.CW) - 1), busy_d & 1, done_d & 1
        if c.HC:
            self.cnt2, self.busy2, self.done2 = cnt2_d & ((1 << c.CW) - 1), busy2_d & 1, done2_d & 1
            self.cerr = cerr_d & 1
        self.p_acc, self.p2, self.pr, self.pc = p_d, p2_d, pr_d, pc_d
        self.alarm_r = alarm_r_ = alarm_d & 1
        del alarm_r_


def run_tile(cfg: Cfg, A, W, mode: int = MODE_NONE, idx: int = 0, cycle: int = 0):
    """Run one tile with at most one fault, mirroring the harness protocol.

    Returns (done, alarm, C, cycles) where C is a signed AW-bit N x N list (acc at the
    sampling cycle) and cycles is the cycle index at which done was first seen (-1 on hang).
    """
    A = [[sx(int(v), cfg.DW) for v in row] for row in A]
    W = [[sx(int(v), cfg.DW) for v in row] for row in W]
    t = Tile(cfg)
    t.step(start=0)                       # reset state is all-zero
    t.step(start=1, a_flat=A, w_flat=W)   # start edge
    c = 0
    while True:
        if t.done_o:
            C = [[sx(t.acc[i][j], cfg.AW) for j in range(cfg.N)] for i in range(cfg.N)]
            return 1, t.alarm_o, C, c
        if c >= cfg.WD:
            return 0, 0, None, -1
        fen = 0
        if mode == MODE_FLIP:
            fen = int(c == cycle)
        elif mode in (MODE_SA0, MODE_SA1):
            fen = 1
        t.step(start=0, fi_en=fen, fi_mode=max(mode, 0), fi_idx=idx)
        c += 1
