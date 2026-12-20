#!/usr/bin/env python3
"""Technology-independent area proxy: yosys `synth; stat` of sdc_tile with FI=0 for CHK = 0, 1 (WM 0..4), 2,
for the sized checker (OPT=1, default) and the week-2 full-width reference (OPT=0).
Not a layout or timing result; only a relative cost of the checkers (cells and estimated $-cell bits)."""
import os, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tools = os.environ.get("SDC_TOOLS")
env = dict(os.environ)
if tools:
    env["PATH"] = tools + os.pathsep + env["PATH"]
ys = next(n for n in ("yosys", "yowasp-yosys") if shutil.which(n, path=env["PATH"]))
work = ROOT / "build" / "synth"
work.mkdir(parents=True, exist_ok=True)
for f in ("sdc_tile.v", "sdc_layout.vh"):
    shutil.copy(ROOT / "rtl" / f, work / f)
N, K, DW, AW = (int(x) for x in (sys.argv[1:5] if len(sys.argv) >= 5 else (4, 4, 8, 32)))
# optional: a subset, e.g.  gate_counts.py 8 4 8 32 1  0:0,1:0,1:3,2:0   (OPT, then CHK:WM pairs)
OPTS = (int(sys.argv[5]),) if len(sys.argv) >= 6 else (1, 0)
PAIRS = [tuple(int(v) for v in p.split(":")) for p in sys.argv[6].split(",")] if len(sys.argv) >= 7 else \
    [(0, 0), (1, 0), (1, 1), (1, 2), (1, 3), (1, 4), (2, 0)]
HC = int(sys.argv[7]) if len(sys.argv) >= 8 else 0      # 1: hardened sequencer
RC = int(sys.argv[8]) if len(sys.argv) >= 9 else 0      # 1: read-out check
rows = []
for opt, chk, wm in [(o, c, w) for o in OPTS for c, w in PAIRS]:
    script = (f"read_verilog -I. sdc_tile.v\nchparam -set N {N} -set K {K} -set DW {DW} -set AW {AW} -set CHK {chk} -set WM {wm} -set FI 0 -set OPT {opt} -set HC {HC} -set RC {RC} sdc_tile\n"
              f"synth -top sdc_tile -flatten\ntee -o stat_{chk}{wm}.txt stat\n")
    (work / "s.ys").write_text(script)
    r = subprocess.run([ys, "-q", "s.ys"], cwd=work, capture_output=True, text=True, env=env)
    if r.returncode:
        print(r.stdout[-1500:], r.stderr[-1500:]); sys.exit(1)
    txt = (work / f"stat_{chk}{wm}.txt").read_text()
    cells = re.findall(r"^\s*(\d+)\s+cells\s*$|^\s*(\d+)\s+cells$", txt, re.M)
    m = re.search(r"Number of cells:\s+(\d+)|(\d+)\s+cells", txt)
    n = next(int(g) for g in m.groups() if g)
    rows.append((opt, chk, wm, n))
print(f"N={N} K={K} DW={DW} AW={AW} HC={HC} RC={RC}  (yosys generic cells after `synth -flatten`; FI=0)")
for opt in OPTS:
    base = next(n for o, c, w, n in rows if o == opt and c == 0)
    print("OPT=1 sized checker arithmetic (default)" if opt else "OPT=0 week-2 reference, full-width checker arithmetic")
    for o, chk, wm, n in rows:
        if o == opt:
            print(f"  CHK={chk} WM={wm}: {n:7d} cells   {100 * (n - base) / base:+6.1f}% vs CHK=0")
