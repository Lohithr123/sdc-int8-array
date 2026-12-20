#!/usr/bin/env python3
"""Error-form lemma at full width: one SMT query per concrete fault (site, cycle, mode).

For every activation and weight pipeline-register bit, every compute-window flip cycle, and
stuck-at 0 / 1, prove with Bitwuzla that the faulty tile outputs the product with the corrupted
operands substituted in the consuming PEs (formal/sdc_errform_fv.v). Operands stay symbolic.

    python formal/run_errform.py --cfg 4 4 8 32 --wm 3 --jobs 2 --out results/formal/errform.jsonl

One yosys model per mode; each query pins fidx and fcyc to constants (top-level equalities that
Bitwuzla substitutes before bit-blasting). UNSAT = the lemma holds for that fault.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "formal"))
import bmc                                   # noqa: E402
from run_formal import tool_env, yosys_cmd   # noqa: E402
from sdcbench.config import Cfg              # noqa: E402

TOP = "sdc_errform_fv"


def uf_module(DW: int, wdir: Path) -> Path:
    """sdc_mul as an arbitrary function f with f(x, 0) = f(0, y) = 0. Signed multiplication is one
    such function, so a lemma proved for every f holds for the real multiplier."""
    z, zz = f"(_ bv0 {DW})", f"(_ bv0 {2 * DW})"
    v = f"""(* smtlib2_module *)
module sdc_mul (a, b, p);
  parameter W = {DW};
  input [{DW - 1}:0] a;
  input [{DW - 1}:0] b;
  (* smtlib2_comb_expr = "(ite (or (= a {z}) (= b {z})) {zz} (sdc_umul a b))" *)
  output [{2 * DW - 1}:0] p;
endmodule
"""
    wdir.mkdir(parents=True, exist_ok=True)
    f = wdir.parent / f"sdc_mul_uf_DW{DW}.v"
    f.write_text(v)
    return f


def uf_decl(DW: int) -> str:
    return f"(declare-fun sdc_umul ((_ BitVec {DW}) (_ BitVec {DW})) (_ BitVec {2 * DW}))\n"


def query(model_path: str, depth: int, fidx: int, fcyc: int, tlimit_ms: int, pin_cyc: bool, dw: int, span: int = 1) -> dict:
    import bitwuzla as bz
    t0 = time.time()
    tm = bz.TermManager()
    opts = bz.Options()
    opts.set(bz.Option.PRODUCE_MODELS, True)
    opts.set(bz.Option.TIME_LIMIT_PER, tlimit_ms)
    parser = bz.Parser(tm, opts, "smt2", 10)
    text = bmc.unroll(uf_decl(dw) + Path(model_path).read_text(), depth, top=TOP)
    if span == 1:
        text += f"\n(assert (= (|{TOP}_n fidx| s0) (_ bv{fidx} 32)))\n"
    else:                                        # every bit of one register in a single query
        text += (f"\n(assert (bvuge (|{TOP}_n fidx| s0) (_ bv{fidx} 32)))\n"
                 f"(assert (bvult (|{TOP}_n fidx| s0) (_ bv{fidx + span} 32)))\n")
    if pin_cyc:                                  # stuck-at models do not use fcyc (yosys removes it)
        text += f"(assert (= (|{TOP}_n fcyc| s0) (_ bv{fcyc} 8)))\n"
    parser.parse(text, True, False)
    inst = parser.bitwuzla()
    res = inst.check_sat()
    out = {"fidx": fidx, "span": span, "fcyc": fcyc, "result": str(res).split(".")[-1].lower(), "seconds": round(time.time() - t0, 2)}
    if res == bz.Result.SAT:
        for n in ("a_flat", "w_flat"):
            try:
                out[n] = int(inst.get_value(parser.parse_term(f"(|{TOP}_n {n}| s0)")).value(10))
            except bz.BitwuzlaException:
                out[n] = 0
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", type=int, nargs=4, default=[4, 4, 8, 32], metavar=("N", "K", "DW", "AW"))
    ap.add_argument("--wm", type=int, default=3)
    ap.add_argument("--modes", type=int, nargs="+", default=[0, 1, 2])
    ap.add_argument("--classes", nargs="+", default=["ACT", "WGT"])
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--tlimit", type=int, default=600, help="seconds per query")
    ap.add_argument("--limit", type=int, default=0, help="run only the first n queries (smoke test)")
    ap.add_argument("--perreg", action="store_true", help="one query per register (all its bits), not per bit")
    ap.add_argument("--allcyc", action="store_true", help="flips: every compute cycle in one query (fcyc left symbolic, fcyc < T)")
    ap.add_argument("--control", action="store_true", help="wrong expectation (flips one operand later): must give counterexamples")
    ap.add_argument("--out", default=str(ROOT / "results/formal/errform.jsonl"))
    a = ap.parse_args()
    os.environ.update(tool_env())
    N, K, DW, AW = a.cfg
    c = Cfg(N, K, DW, AW, 1, a.wm)
    depth = c.WD + 3
    tag = f"N{N}_K{K}_DW{DW}_AW{AW}_CHK1_WM{a.wm}"
    work = ROOT / "formal/work/errform"
    todo = []
    for mode in a.modes:
        wdir = work / f"{tag}_M{mode}{'_ctrl' if a.control else ''}"
        t0 = time.time()
        model = bmc.make_model({"N": N, "K": K, "DW": DW, "AW": AW, "CHK": 1, "WM": a.wm, "MODE": mode, "CTRL": int(a.control)},
                               ROOT / "rtl", ROOT / "formal", wdir, yosys_cmd(), top=TOP, wrapper="sdc_errform_fv.v",
                               extra=(uf_module(DW, wdir),), defines=("SDC_MUL_UF",))
        print(f"model {wdir.name}: {time.time() - t0:.1f}s, {model.stat().st_size // 1024} KiB", flush=True)
        for cls in a.classes:
            lo = c.offsets[cls]
            step = DW if a.perreg else 1
            for site in range(lo, lo + c.sizes[cls], step):
                for cyc in (range(c.T) if (mode == 0 and not a.allcyc) else [-1 if mode == 0 else 0]):
                    todo.append((mode, cls, site, cyc, str(model)))
    if a.limit:
        todo = todo[: a.limit]
    print(f"{len(todo)} queries, {a.jobs} workers", flush=True)
    t_all = time.time()
    n = {"unsat": 0, "sat": 0, "unknown": 0}
    with open(a.out, "a") as fo, ProcessPoolExecutor(a.jobs) as ex:
        span = DW if a.perreg else 1
        futs = {ex.submit(query, m, depth, s, cy, a.tlimit * 1000, mo == 0 and cy >= 0, DW, span): (mo, cl) for mo, cl, s, cy, m in todo}
        for f in as_completed(futs):
            mo, cl = futs[f]
            r = f.result()
            rec = {"cfg": tag, "mode": mo, "cls": cl, "control": a.control, **r}
            n[r["result"]] = n.get(r["result"], 0) + 1
            fo.write(json.dumps(rec) + "\n")
            fo.flush()
            if r["result"] != "unsat" and not a.control:
                print("NOT PROVEN", json.dumps(rec)[:300], flush=True)
    print(f"done in {time.time() - t_all:.0f}s: proved {n['unsat']}, counterexamples {n['sat']}, "
          f"undecided {n['unknown']}", flush=True)


if __name__ == "__main__":
    main()
