#!/usr/bin/env python3
"""Run the formal proof matrix for sdc_tile and cross-check every counterexample.

Backends (--backend):
  bmc   (default) yosys -> SMT2 (write_smt2 -stbv) -> one unrolled query -> Bitwuzla   [formal/bmc.py]
  sby   SymbiYosys `smtbmc z3` task per job (the standard flow; slower on UNSAT proofs, see docs/STATUS.md)

For each job (config x checker x fault class x fault mode) the result is
  PASS     property holds for every symbolic A, W, fault site and fault cycle of the job (UNSAT)
  FAIL     a counterexample exists; it is replayed in the independent Python model AND in the
           Verilator build of the same RTL, and both outcomes are recorded
  TIMEOUT  no answer within --timeout (reported as such, never counted as PASS)
One JSON line per job is appended to results/formal/results.jsonl.

Usage:  python formal/run_formal.py --suite tiny [--timeout 150] [--jobs 1]
Tools: yosys and (for --backend sby) sby/z3 on PATH; with the pip packages (yowasp-yosys, z3-solver,
bitwuzla) set $SDC_TOOLS to a directory holding `yosys`, `yosys-smtbmc`, `yosys-witness` wrapper scripts
that exec the yowasp-* commands (see docs/STATUS.md).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'formal'))
import bmc  # noqa: E402
from sdcbench.campaign import OUTCOMES, classify_scalar  # noqa: E402
from sdcbench.config import CLASSES, Cfg, MODE_FLIP, MODE_SA0, MODE_SA1  # noqa: E402
from sdcbench.model import run_tile  # noqa: E402

CLS_ID = {"ACC": 0, "ACT": 1, "WGT": 2, "CTL": 3, "CHK": 4, "ALL": 5}
# fault-mode label -> (MODE param, FWIN param)
MODES = {"flip": (0, 0), "flip_chk": (0, 1), "sa0": (1, 0), "sa1": (2, 0)}


@dataclass(frozen=True)
class Job:
    N: int
    K: int
    DW: int
    AW: int
    CHK: int
    WM: int
    cls: str
    mode: str          # key of MODES
    prop: int = 0      # 0 safety (no SDC), 1 liveness (no hang)
    HC: int = 0        # 1: hardened sequencer
    RC: int = 0        # 1: read-out check

    @property
    def cfg(self) -> Cfg:
        return Cfg(self.N, self.K, self.DW, self.AW, self.CHK, self.WM, self.HC, self.RC)

    @property
    def name(self) -> str:
        return f"{self.cfg.tag()}_{self.cls}_{self.mode}_p{self.prop}"


def sby_text(job: Job, engine: str, wdir: Path) -> str:
    c = job.cfg
    mode, fwin = MODES[job.mode]
    if job.prop == 1:
        fwin = 2
    depth = c.WD + 3
    ps = (f"-set N {job.N} -set K {job.K} -set DW {job.DW} -set AW {job.AW} -set CHK {job.CHK} -set WM {job.WM} -set HC {job.HC} -set RC {job.RC} "
          f"-set CLS {CLS_ID[job.cls]} -set MODE {mode} -set FWIN {fwin} -set PROP {job.prop}")
    return f"""[options]
mode bmc
depth {depth}
multiclock off

[engines]
{engine}

[script]
read_verilog -formal -I. sdc_tile.v
read_verilog -formal -I. sdc_tile_fv.v
chparam {ps} sdc_tile_fv
prep -top sdc_tile_fv

[files]
{ROOT / 'rtl' / 'sdc_tile.v'}
{ROOT / 'rtl' / 'sdc_layout.vh'}
{ROOT / 'formal' / 'sdc_tile_fv.v'}
"""


def tool_env() -> dict:
    env = dict(os.environ)
    tools = os.environ.get("SDC_TOOLS")
    if tools:
        env["PATH"] = tools + os.pathsep + env["PATH"]
    return env


def sby_cmd() -> str:
    for n in ("sby", "yowasp-sby"):
        if shutil.which(n, path=tool_env()["PATH"]):
            return n
    raise RuntimeError("no sby found")


def unpack(flat: int, rows: int, cols: int, width: int):
    m = (1 << width) - 1
    return [[(flat >> ((r * cols + c) * width)) & m for c in range(cols)] for r in range(rows)]


def sx(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def replay(job: Job, vals: dict) -> dict:
    """Replay the solver's counterexample in the Python twin and in the Verilator RTL build."""
    from sdcbench.sim import Sim
    import numpy as np
    c = job.cfg
    A = [[sx(v, c.DW) for v in row] for row in unpack(vals["a_flat"], c.N, c.K, c.DW)]
    W = [[sx(v, c.DW) for v in row] for row in unpack(vals["w_flat"], c.K, c.N, c.DW)]
    mode = MODES[job.mode][0]
    idx, cyc = vals["fidx"], vals["fcyc"]
    d, al, C, _ = run_tile(c, A, W, mode, idx, cyc)
    twin = OUTCOMES[classify_scalar(c, A, W, d, al, C)]
    s = Sim(c)
    out = s.run(s.make_requests(np.array([A]), np.array([W]), mode, idx, cyc))[0]
    rtl_C = out[3:].reshape(c.N, c.N)
    rtl = OUTCOMES[classify_scalar(c, A, W, out[0], out[1], rtl_C)]
    cls, reg, bit = c.decode(idx)
    return {"A": A, "W": W, "site": idx, "site_reg": reg, "site_bit": bit, "cycle": cyc,
            "twin": twin, "rtl": rtl}


def yosys_cmd() -> list:
    for n in ("yosys", "yowasp-yosys"):
        if shutil.which(n, path=tool_env()["PATH"]):
            return [n]
    raise RuntimeError("no yosys found")


def run_job(job: Job, backend: str, engine: str, timeout: int, work: Path) -> dict:
    wdir = work / job.name
    if wdir.exists():
        shutil.rmtree(wdir)
    wdir.mkdir(parents=True)
    c = job.cfg
    mode, fwin = MODES[job.mode]
    if job.prop == 1:
        fwin = 2
    rec = {**asdict(job), "name": job.name, "backend": backend, "nsites": c.nsites, "depth": c.WD + 3}
    if backend == "bmc":
        params = dict(N=job.N, K=job.K, DW=job.DW, AW=job.AW, CHK=job.CHK, WM=job.WM, HC=job.HC, RC=job.RC,
                      CLS=CLS_ID[job.cls], MODE=mode, FWIN=fwin, PROP=job.prop)
        os.environ["PATH"] = tool_env()["PATH"]
        r = bmc.run(params, c.WD + 3, wdir, yosys_cmd(), solver=engine, timeout=timeout)
        rec.update(r)
        rec["engine"] = engine
        if r["status"] == "FAIL" and "cex" in r and job.prop == 0:
            rec["replay"] = replay(job, r["cex"])
        return rec
    # sby backend
    f = wdir / "job.sby"
    f.write_text(sby_text(job, engine, wdir))
    t0 = time.time()
    try:
        p = subprocess.run([sby_cmd(), "-f", "-d", str(wdir / "run"), str(f)], capture_output=True, text=True,
                           timeout=timeout, env=tool_env(), cwd=wdir)
        log = p.stdout + p.stderr
        status = "ERROR"
        if "DONE (PASS" in log:
            status = "PASS"
        elif "DONE (FAIL" in log:
            status = "FAIL"
    except subprocess.TimeoutExpired as e:
        log = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        status = "TIMEOUT"
    rec.update({"status": status, "seconds": round(time.time() - t0, 2), "engine": engine})
    if status == "FAIL":
        vals = {m.group(1): int(m.group(2)) for m in re.finditer(r"Value for anyconst \S*?\.(\w+) \([^)]*\): (\d+)", log)}
        if all(k in vals for k in ("a_flat", "w_flat", "fidx", "fcyc")):
            rec["cex"] = vals
            if job.prop == 0:
                rec["replay"] = replay(job, vals)
    return rec


def suites() -> dict:
    S = {}
    cls5 = ["ACC", "ACT", "WGT", "CTL", "CHK"]
    modes = ["flip", "flip_chk", "sa0", "sa1"]

    def mk(cfgs, chks, hc=0, classes=cls5, rc=0, only_modes=None):
        jobs = []
        for (N, K, DW, AW) in cfgs:
            for CHK, WM in chks:
                for cls in classes:
                    if CHK == 0 and cls == "CHK":
                        continue
                    for m in (only_modes or modes):
                        jobs.append(Job(N, K, DW, AW, CHK, WM, cls, m, 0, hc, rc))
                    if not only_modes:
                        jobs.append(Job(N, K, DW, AW, CHK, WM, cls, "flip", 1, hc, rc))
        return jobs

    allchk = [(0, 0), (1, 0), (1, 1), (2, 0), (2, 1)]
    S["smoke"] = mk([(2, 2, 2, 4)], [(1, 0), (2, 0)])
    S["tiny"] = mk([(2, 2, 2, 4)], allchk)
    S["tiny3"] = mk([(3, 2, 2, 4)], [(1, 0), (1, 1), (2, 0)])
    S["mid"] = mk([(2, 2, 3, 6)], [(1, 0), (2, 0)])
    S["wide"] = mk([(2, 2, 8, 32), (3, 3, 8, 32)], [(1, 0), (1, 1), (2, 0)])
    S["int8"] = mk([(4, 4, 8, 32)], [(1, 1), (2, 0)])
    # week 2: wide-weight scalar checks. AW=5 >= 2*DW + clog2(K) + 1, so no fault-free wrap.
    S["weighted"] = mk([(3, 2, 2, 5)], [(1, 2), (1, 3), (1, 4)])
    # week 6: hardened sequencer. (4, 4, 2, 7) has exactly the control logic of the N=4, K=4 INT8 tile
    # (T and the counter width depend on N and K only); only the data widths are small.
    S["hctl"] = mk([(2, 2, 2, 4), (3, 2, 2, 4), (4, 4, 2, 7)], [(0, 0), (1, 0)], hc=1, classes=["CTL"])
    S["hctl_base"] = mk([(4, 4, 2, 7)], [(0, 0), (1, 0)], hc=0, classes=["CTL"])
    # week 7: read-out check. Accumulator flips in the check cycle, with and without RC
    S["rc"] = (mk([(2, 2, 2, 4), (3, 2, 2, 4)], [(1, 0), (2, 0)], classes=["ACC", "CHK"], rc=1, only_modes=["flip_chk"]) +
               mk([(2, 2, 2, 4), (3, 2, 2, 4)], [(1, 0), (2, 0)], classes=["ACC", "CHK"], rc=0, only_modes=["flip_chk"]))
    return S


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="smoke")
    ap.add_argument("--backend", default="bmc", choices=["bmc", "sby"])
    ap.add_argument("--engine", default="")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--out", default=str(ROOT / "results" / "formal" / "results.jsonl"))
    ap.add_argument("--only", default="", help="substring filter on job name")
    a = ap.parse_args()
    if not a.engine:
        a.engine = "bitwuzla" if a.backend == "bmc" else "smtbmc z3"
    S = suites()
    jobs = [j for j in S[a.suite] if re.search(a.only, j.name)]
    work = ROOT / "formal" / "work"
    work.mkdir(exist_ok=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            try:
                r = json.loads(line)
                if r["status"] in ("PASS", "FAIL") and r.get("engine") == a.engine and r.get("backend", "sby") == a.backend:
                    done.add(r["name"])
            except Exception:
                pass
    todo = [j for j in jobs if j.name not in done]
    print(f"{len(jobs)} jobs in suite '{a.suite}', {len(todo)} to run", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex, out.open("a") as fh:
        for rec in ex.map(lambda j: run_job(j, a.backend, a.engine, a.timeout, work), todo):
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            rp = rec.get("replay")
            extra = f"  replay twin={rp['twin']} rtl={rp['rtl']} @{rp['site_reg']}[{rp['site_bit']}] c={rp['cycle']}" if rp else ""
            print(f"{rec['status']:7s} {rec['seconds']:7.1f}s {rec['name']}{extra}", flush=True)


if __name__ == "__main__":
    main()
