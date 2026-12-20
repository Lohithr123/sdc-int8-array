#!/usr/bin/env python3
"""Aggregate raw campaign outputs (results/campaign/*.npz, results/ai/*.csv) into tables (results/summary/*.csv).
Confidence intervals: percentile bootstrap over data samples (the independent unit) for tile campaigns,
Wilson intervals over faults for the application-level campaigns."""
from __future__ import annotations

import glob
import sys
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUTCOMES = ["BENIGN", "DETECTED", "FALSE_ALARM", "SDC", "HANG"]
SDC = 3
WINDOWS = {"flip_compute": lambda g, T: (g[:, 0] == 0) & (g[:, 2] < T),
           "flip_checkcycle": lambda g, T: (g[:, 0] == 0) & (g[:, 2] == T),
           "stuck0": lambda g, T: g[:, 0] == 1,
           "stuck1": lambda g, T: g[:, 0] == 2}


def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def boot_ci(per_sample: np.ndarray, rng, B=2000):
    n = len(per_sample)
    idx = rng.integers(0, n, (B, n))
    m = per_sample[idx].mean(axis=1)
    return np.percentile(m, [2.5, 97.5])


def tile_table() -> pd.DataFrame:
    rows = []
    for f in sorted(glob.glob(str(ROOT / "results/campaign/tile_*.npz"))):
        rng = np.random.default_rng([1, zlib.crc32(Path(f).name.encode())])   # per file: adding files changes no other interval
        z = np.load(f, allow_pickle=False)
        cv = [int(v) for v in z["cfg"]]
        N, K, DW, AW, CHK, WM = cv[:6]
        HC = cv[6] if len(cv) > 6 else 0
        RC = cv[7] if len(cv) > 7 else 0
        T = K + 2 * N - 2
        grid, out, cls = z["grid"], z["outcomes"], z["site_class"]
        dist = Path(f).stem.rsplit("_", 1)[1]
        gcls = cls[grid[:, 1]]
        for wname, wf in WINDOWS.items():
            wm = wf(grid, T)
            for c in ["ALL", "ACC", "ACT", "WGT", "CTL", "CHK"]:
                sel = wm & ((gcls == c) if c != "ALL" else True)
                if sel.sum() == 0:
                    continue
                o = out[:, sel]
                rate = (o == SDC).mean(axis=1)                       # per data sample
                lo, hi = boot_ci(rate, rng) if rate.std() > 0 else (rate.mean(), rate.mean())
                # sites with at least one SDC over all data samples
                sites = np.unique(grid[sel, 1])
                any_sdc = ((out[:, sel] == SDC).any(axis=0))
                sdc_sites = len(np.unique(grid[sel][any_sdc, 1]))
                row = dict(N=N, K=K, DW=DW, AW=AW, CHK=CHK, WM=WM, HC=HC, RC=RC, data=dist, window=wname, cls=c,
                           n_data=out.shape[0], n_points=int(sel.sum()), sims=int(o.size),
                           sdc_rate=rate.mean(), sdc_lo=lo, sdc_hi=hi, sites=len(sites), sites_with_sdc=sdc_sites)
                for i, nm in enumerate(OUTCOMES):
                    row[nm.lower()] = float((o == i).mean())
                rows.append(row)
    return pd.DataFrame(rows)


def ai_tables():
    tr, pm = [], []
    for f in sorted(glob.glob(str(ROOT / "results/ai/transient_*.csv"))):
        d = pd.read_csv(f)
        chk = int(Path(f).stem.split("CHK")[1][0])
        d["CHK"] = chk
        tr.append(d)
    for f in sorted(glob.glob(str(ROOT / "results/ai/permanent_*.csv"))):
        d = pd.read_csv(f)
        d["CHK"] = int(Path(f).stem.split("CHK")[1][0])
        pm.append(d)
    return (pd.concat(tr) if tr else pd.DataFrame()), (pd.concat(pm) if pm else pd.DataFrame())


def ai_summary(tr: pd.DataFrame, pm: pd.DataFrame):
    rows = []
    for chk, d in tr.groupby("CHK"):
        for cls in ["ALL", "ACC", "ACT", "WGT", "CTL", "CHK"]:
            s = d if cls == "ALL" else d[d.cls == cls]
            if len(s) == 0:
                continue
            tile_sdc = (s.tile_outcome == SDC)
            ai_sdc = (s.top1_flips > 0) & (s.alarm == 0) & (s.hang == 0)
            ai_flip = s.top1_flips > 0
            row = dict(CHK=chk, cls=cls, n=len(s), tile_sdc=int(tile_sdc.sum()), ai_flip=int(ai_flip.sum()),
                       ai_sdc=int(ai_sdc.sum()), hang=int((s.hang == 1).sum()),
                       ai_sdc_given_tile_sdc=(int((ai_sdc & tile_sdc).sum()) / max(int(tile_sdc.sum()), 1)),
                       tile_sdc_n=int(tile_sdc.sum()))
            row["ai_sdc_lo"], row["ai_sdc_hi"] = wilson(int(ai_sdc.sum()), len(s))
            row["tile_sdc_lo"], row["tile_sdc_hi"] = wilson(int(tile_sdc.sum()), len(s))
            rows.append(row)
    perm = []
    for chk, d in pm.groupby("CHK"):
        for cls in ["ALL", "ACC", "ACT", "WGT", "CTL", "CHK"]:
            s = d if cls == "ALL" else d[d.cls == cls]
            if len(s) == 0:
                continue
            perm.append(dict(CHK=chk, cls=cls, n=len(s),
                             any_flip=int((s.top1_flips > 0).sum()),
                             any_alarm=int((s.images_alarmed > 0).sum()),
                             undetected_flip=int((s.top1_flips_undetected > 0).sum()),
                             hang=int((s.images_hung > 0).sum())))
    return pd.DataFrame(rows), pd.DataFrame(perm)


if __name__ == "__main__":
    out = ROOT / "results" / "summary"
    out.mkdir(parents=True, exist_ok=True)
    t = tile_table()
    t.to_csv(out / "tile_summary.csv", index=False)
    tr, pm = ai_tables()
    a, p = ai_summary(tr, pm)
    a.to_csv(out / "ai_transient_summary.csv", index=False)
    p.to_csv(out / "ai_permanent_summary.csv", index=False)
    print("wrote", [x.name for x in out.glob("*.csv")])
