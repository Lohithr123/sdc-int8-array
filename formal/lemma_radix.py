#!/usr/bin/env python3
"""Radix lemma at full width (week 3): the weighted error of one operand-register fault cannot
vanish modulo 2^CKW.

Input to the lemma is the error form that formal/run_errform.py proves from the RTL:
  flip of bit b in a_r[i][j]:   Delta_{i,j'} = e * x_{j'}          for j' > j, zero elsewhere
  stuck bit b in a_r[i][j]:     Delta_{i,j'} = sum_k e_k * x_{k,j'} for j' > j, zero elsewhere
where e (e_k) is the change of the corrupted operand(s) and x the weights they meet. Weight-register
faults give the same with rows and columns swapped. The checker sees
  S = sum u_i v_j Delta_ij  (mod 2^CKW),  u_i = v_i = 2^(RB*i).
With no accumulator overflow (AW >= 2*DW + clog2(K) + 1) every Delta is the exact integer above,
so it is computed here exactly at CKW + 2*DW + 8 bits and reduced.

Only the last row of registers (i = N-1) is queried for activation registers. That is the hardest case: the weighted
error of a register at row i is 2^(RB*i) times the one at row 0, so a cancellation at any row i < N-1 would give one
at row N-1 too (S = 0 mod 2^CKW implies 2^(RB*(N-1-i)) * S = 0 mod 2^CKW). Weight registers give the same set of
exponents with rows and columns swapped, so these queries cover them.

For every register position, bit and suffix the script asks Bitwuzla for operands with some
Delta != 0 and S == 0 (mod 2^CKW).  UNSAT = no such operands exist.  The same queries with the
weightings that the argument says fail (WM=2 for flips, WM=3 for stuck-at) must come back SAT;
they are run as controls so that a vacuous encoding would show.

    python formal/lemma_radix.py --out results/formal/lemma_radix.jsonl
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sdcbench.config import Cfg   # noqa: E402

import bitwuzla as bz             # noqa: E402


def check(N: int, K: int, DW: int, AW: int, wm: int, mode: str, i: int, j: int, b: int, tlimit_ms: int,
          dual: bool = False) -> dict:
    """mode 'flip' | 'sa0' | 'sa1'. Register at row i, column j; its suffix is j' = j+1 .. N-1."""
    c = Cfg(N, K, DW, AW, 3 if dual else 1, wm)
    RB, CKW = c.RB, c.CKW
    W = CKW + 2 * DW + 8                       # width of the weighted sum before reduction mod 2^CKW
    tm = bz.TermManager()
    opts = bz.Options()
    opts.set(bz.Option.PRODUCE_MODELS, True)
    opts.set(bz.Option.TIME_LIMIT_PER, tlimit_ms)
    s = bz.Bitwuzla(tm, opts)
    bvD = tm.mk_bv_sort(DW)
    mask = tm.mk_bv_value(bvD, 1 << b)
    nk = 1 if mode == "flip" else K
    # small exact widths first: e has DW+1 bits, e*x 2*DW+1, a sum of nk of them 2*DW+1+clog2(nk)
    P = 2 * DW + 2 + max(1, (nk - 1).bit_length())
    ext = lambda t, frm, to: tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [t], [to - frm])
    zero = lambda w: tm.mk_bv_value(tm.mk_bv_sort(w), 0)

    def corrupt(t):
        if mode == "flip":
            return tm.mk_term(bz.Kind.BV_XOR, [t, mask])
        if mode == "sa0":
            return tm.mk_term(bz.Kind.BV_AND, [t, tm.mk_term(bz.Kind.BV_NOT, [mask])])
        return tm.mk_term(bz.Kind.BV_OR, [t, mask])

    L = N - 1 - j
    a = [tm.mk_const(bvD, f"a{k}") for k in range(nk)]                 # operands through the register
    e = [tm.mk_term(bz.Kind.BV_SUB, [ext(corrupt(ak), DW, P), ext(ak, DW, P)]) for ak in a]
    x = [[tm.mk_const(bvD, f"x{k}_{m}") for m in range(L)] for k in range(nk)]
    deltas = []
    for m in range(L):
        d = zero(P)
        for k in range(nk):
            d = tm.mk_term(bz.Kind.BV_ADD, [d, tm.mk_term(bz.Kind.BV_MUL, [e[k], ext(x[k][m], DW, P)])])
        deltas.append(d)                                               # exact: |d| < 2^(P-1)
    def wsum(shifts):
        acc = zero(W)
        for d, sh in zip(deltas, shifts):
            term = tm.mk_term(bz.Kind.BV_SHL, [ext(d, P, W), tm.mk_bv_value(tm.mk_bv_sort(W), sh)])
            acc = tm.mk_term(bz.Kind.BV_ADD, [acc, term])
        return tm.mk_term(bz.Kind.BV_EXTRACT, [acc], [CKW - 1, 0])
    if not dual:     # CHK=1: u_i v_j = 2^(RB*(i+j))
        S_mod = wsum([RB * (i + j + 1 + m) for m in range(L)])
    else:            # CHK=3: column-weighted check 2^(RB*j') and row-weighted check 2^(RB*i); both must miss
        S_mod = wsum([RB * (j + 1 + m) for m in range(L)])
        s.assert_formula(tm.mk_term(bz.Kind.EQUAL, [wsum([RB * i] * L), tm.mk_bv_value(tm.mk_bv_sort(CKW), 0)]))
    some_err = tm.mk_term(bz.Kind.OR, [tm.mk_term(bz.Kind.DISTINCT, [d, zero(P)]) for d in deltas]) if L > 1 else \
        tm.mk_term(bz.Kind.DISTINCT, [deltas[0], zero(P)])
    s.assert_formula(some_err)
    s.assert_formula(tm.mk_term(bz.Kind.EQUAL, [S_mod, tm.mk_bv_value(tm.mk_bv_sort(CKW), 0)]))
    t0 = time.time()
    r = s.check_sat()
    out = {"N": N, "K": K, "DW": DW, "AW": AW, "CHK": 3 if dual else 1, "WM": wm, "RB": RB, "CKW": CKW, "mode": mode,
           "i": i, "j": j, "bit": b, "result": str(r).split(".")[-1].lower(), "seconds": round(time.time() - t0, 3)}
    if r == bz.Result.SAT:
        val = lambda t: int(s.get_value(t).value(2), 2)
        sg = lambda v: v - (1 << DW) if v >> (DW - 1) else v
        out["a"] = [sg(val(t)) for t in a]
        out["x"] = [[sg(val(t)) for t in row] for row in x]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--N", type=int, nargs="+", default=[2, 3, 4, 8])
    ap.add_argument("--K", type=int, nargs="+", default=[4, 8, 16])
    ap.add_argument("--DW", type=int, default=8)
    ap.add_argument("--AW", type=int, default=32)
    ap.add_argument("--tlimit", type=int, default=300)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--dual", action="store_true", help="the CHK=3 dual check instead of the CHK=1 scalar check")
    ap.add_argument("--out", default=str(ROOT / "results/formal/lemma_radix.jsonl"))
    a = ap.parse_args()
    # (wm, mode, expected): the claims, then the controls that must find a cancellation
    plan = [(3, "flip", "unsat"), (4, "flip", "unsat"), (4, "sa0", "unsat"), (4, "sa1", "unsat"),
            (2, "flip", "sat"), (3, "sa0", "sat"), (3, "sa1", "sat")]
    tally = {}
    t_all = time.time()
    jobs = []
    for N in a.N:
        for K in a.K:
            if a.AW < 2 * a.DW + (K - 1).bit_length() + 1:
                continue
            for wm, mode, expect in plan:
                if wm == 3 and mode == "flip" and K != a.K[0]:
                    continue                                   # WM=3 does not depend on K
                for j in range(N - 1):
                    for b in range(a.DW):
                        if expect == "sat" and j != 0:
                            continue                           # controls: the longest suffix is enough
                        jobs.append((N, K, wm, mode, expect, N - 1, j, b))
    print(f"{len(jobs)} queries", flush=True)
    with open(a.out, "w") as fo, ProcessPoolExecutor(a.jobs) as ex:
        futs = [(jb, ex.submit(check, jb[0], jb[1], a.DW, a.AW, jb[2], jb[3], jb[5], jb[6], jb[7], a.tlimit * 1000, a.dual))
                for jb in jobs]
        for jb, f in futs:
            N, K, wm, mode, expect = jb[:5]
            r = f.result()
            r["expected"] = expect
            fo.write(json.dumps(r) + "\n")
            fo.flush()
            d = tally.setdefault((N, K, wm, mode, expect), {"unsat": 0, "sat": 0, "unknown": 0, "max_s": 0.0})
            d[r["result"]] += 1
            d["max_s"] = max(d["max_s"], r["seconds"])
    for (N, K, wm, mode, expect), d in sorted(tally.items()):
        if expect == "unsat":
            ok = d["unsat"] == sum(d[k] for k in ("unsat", "sat", "unknown"))
        else:   # a control passes if it finds a cancellation; that needs N >= 3 (N >= 4 for the dual check)
            ok = d["sat"] > 0 if N >= (4 if a.dual else 3) else True
        print(f"N={N} K={K} WM={wm} {mode:4s} expect {expect:5s}: unsat {d['unsat']:4d} sat {d['sat']:3d} "
              f"unknown {d['unknown']} max {d['max_s']:.2f}s  {'OK' if ok else 'MISMATCH'}")
    print(f"total {time.time() - t_all:.0f}s")


if __name__ == "__main__":
    main()
