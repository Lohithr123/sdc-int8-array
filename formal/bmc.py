#!/usr/bin/env python3
"""Bounded model check of the formal wrapper with a bit-blasting SAT-backed SMT solver.

Why not just `sby ... smtbmc z3`?  z3's default strategy did not finish UNSAT (proof) runs
within 5 minutes even for a 2x2, 4-bit array.  Here yosys writes the same transition system
(`write_smt2 -stbv`: the whole state as one bit-vector, no datatypes), this script unrolls it
for `depth` steps exactly as yosys-smtbmc does (init, assumptions in every step, transition,
"some assertion fails in some step") and hands the single query to Bitwuzla (default) or to z3
with an explicit bit-blast + SAT tactic.

UNSAT  => the property holds for every symbolic A, W, fault site, fault cycle in the job's class
          (all steps 0..depth-1, which covers the whole run window; see sdc_tile_fv.v)
SAT    => a concrete counterexample is returned (A, W, site, cycle) for replay.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TOP = "sdc_tile_fv"


def make_model(params: dict, rtl_dir: Path, fv_dir: Path, wdir: Path, yosys: list[str],
               top: str = TOP, wrapper: str = "sdc_tile_fv.v", extra: tuple = (), defines: tuple = ()) -> Path:
    """yosys (a WASI build here) only sees its working directory, so the sources are copied in."""
    wdir.mkdir(parents=True, exist_ok=True)
    for f in (rtl_dir / "sdc_tile.v", rtl_dir / "sdc_layout.vh", fv_dir / wrapper, *extra):
        shutil.copy(f, wdir / Path(f).name)
    pre = "".join(f"read_verilog -formal {Path(f).name}\n" for f in extra)
    dfl = "".join(f" -D{d}" for d in defines)
    ps = " ".join(f"-set {k} {v}" for k, v in params.items())
    ys = f"""{pre}read_verilog -formal{dfl} -I. sdc_tile.v
read_verilog -formal -I. {wrapper}
chparam {ps} {top}
prep -top {top}
flatten
memory_map
opt_clean
async2sync
dffunmap
opt_clean
write_smt2 -stbv -wires model.smt2
"""
    (wdir / "model.ys").write_text(ys)
    r = subprocess.run(yosys + ["-q", "-l", "yosys.log", "model.ys"], capture_output=True, text=True, cwd=wdir)
    if r.returncode != 0:
        raise RuntimeError("yosys failed:\n" + r.stdout[-2000:] + r.stderr[-2000:])
    return wdir / "model.smt2"


def unroll(model: str, depth: int, names=("a_flat", "w_flat", "fidx", "fcyc"), top: str = TOP) -> str:
    TOP = top
    s = [model]
    for k in range(depth):
        s.append(f"(declare-const s{k} |{TOP}_s|)")
    s.append(f"(assert (|{TOP}_i| s0))")
    for k in range(depth):
        s.append(f"(assert (|{TOP}_u| s{k}))")
        s.append(f"(assert (|{TOP}_h| s{k}))")      # hierarchy: binds the state of non-flattened cells
    for k in range(depth - 1):
        s.append(f"(assert (|{TOP}_t| s{k} s{k + 1}))")
    s.append("(assert (or " + " ".join(f"(not (|{TOP}_a| s{k}))" for k in range(depth)) + "))")
    return "\n".join(s)


def worker(smt_path: str, depth: int, solver: str) -> dict:
    model = Path(smt_path).read_text()
    names = ("a_flat", "w_flat", "fidx", "fcyc")
    t0 = time.time()
    if solver == "bitwuzla":
        import bitwuzla as bz
        tm = bz.TermManager()
        opts = bz.Options()
        opts.set(bz.Option.PRODUCE_MODELS, True)
        parser = bz.Parser(tm, opts, "smt2", 10)
        parser.parse(unroll(model, depth), True, False)       # parse_only: declare/assert, no auto check-sat
        inst = parser.bitwuzla()
        res = inst.check_sat()
        out = {"result": str(res).split(".")[-1].lower(), "seconds": round(time.time() - t0, 2)}
        if res == bz.Result.SAT:
            vals = {}
            for n in names:
                try:
                    t = parser.parse_term(f"(|{TOP}_n {n}| s0)")
                    vals[n] = int(inst.get_value(t).value(10))
                except bz.BitwuzlaException:      # an input the property does not depend on was optimised away
                    vals[n] = 0
            out["vals"] = vals
        return out
    if solver == "z3":
        import z3
        sol = z3.Then("simplify", "propagate-values", "solve-eqs", "bit-blast", "sat").solver()
        sol.from_string(unroll(model, depth))
        res = sol.check()
        return {"result": str(res), "seconds": round(time.time() - t0, 2)}
    raise ValueError(solver)


def run(params: dict, depth: int, wdir: Path, yosys: list[str], solver: str = "bitwuzla", timeout: int = 600) -> dict:
    root = Path(__file__).resolve().parent.parent
    t0 = time.time()
    model = make_model(params, root / "rtl", root / "formal", wdir, yosys)
    tgen = time.time() - t0
    p = subprocess.Popen([sys.executable, __file__, "--worker", str(model), "--depth", str(depth), "--solver", solver],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        o, e = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return {"status": "TIMEOUT", "seconds": round(time.time() - t0, 2), "solver": solver}
    if p.returncode != 0:
        return {"status": "ERROR", "seconds": round(time.time() - t0, 2), "solver": solver, "stderr": e[-1500:]}
    r = json.loads(o.strip().splitlines()[-1])
    status = {"unsat": "PASS", "sat": "FAIL"}.get(r["result"], "ERROR")
    rec = {"status": status, "seconds": round(time.time() - t0, 2), "solve_seconds": r["seconds"],
           "model_seconds": round(tgen, 2), "solver": solver}
    if "vals" in r:
        rec["cex"] = r["vals"]
    return rec


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker")
    ap.add_argument("--depth", type=int)
    ap.add_argument("--solver", default="bitwuzla")
    a = ap.parse_args()
    if a.worker:
        print(json.dumps(worker(a.worker, a.depth, a.solver)))
