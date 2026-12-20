"""Build and drive the Verilator simulation of sdc_tile for one configuration."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from .config import Cfg, MODE_NONE

ROOT = Path(__file__).resolve().parent.parent


def _verilator() -> str:
    for name in (os.environ.get("VERILATOR", ""), "verilator-cli", "verilator"):
        if name and shutil.which(name):
            return name
    raise RuntimeError("no verilator found (pip install verilator, or set $VERILATOR)")


class Sim:
    def __init__(self, cfg: Cfg, build_dir: Path | None = None):
        self.cfg = cfg
        self.dir = Path(build_dir or ROOT / "build" / cfg.tag())
        self.exe = self.dir / "sdc_sim"
        self.req_words = 3 + 2 * cfg.N * cfg.K
        self.res_words = 3 + cfg.N * cfg.N
        self._build()

    def _inputs_newer(self) -> bool:
        if not self.exe.exists():
            return True
        t = self.exe.stat().st_mtime
        srcs = [ROOT / "rtl" / "sdc_tile.v", ROOT / "rtl" / "sdc_layout.vh", ROOT / "sim" / "harness.cpp"]
        return any(s.stat().st_mtime > t for s in srcs)

    def _build(self):
        if not self._inputs_newer():
            return
        c = self.cfg
        self.dir.mkdir(parents=True, exist_ok=True)
        cflags = f"-O2 -DCFG_N={c.N} -DCFG_K={c.K} -DCFG_DW={c.DW} -DCFG_AW={c.AW} -DCFG_WD={c.WD}"
        cmd = [_verilator(), "--cc", "--exe", "--build", "-j", "2", "-O3", "--x-assign", "fast", "--x-initial", "fast",
               "-Wno-fatal", "-Wno-WIDTHEXPAND", "-Wno-WIDTHTRUNC", "--top-module", "sdc_tile",
               f"-I{ROOT / 'rtl'}", f"-GN={c.N}", f"-GK={c.K}", f"-GDW={c.DW}", f"-GAW={c.AW}",
               f"-GCHK={c.CHK}", f"-GWM={c.WM}", f"-GHC={c.HC}", f"-GRC={c.RC}", "-GFI=1", "--Mdir", str(self.dir), "-o", "sdc_sim",
               "-CFLAGS", cflags, str(ROOT / "rtl" / "sdc_tile.v"), str(ROOT / "sim" / "harness.cpp")]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not self.exe.exists():
            raise RuntimeError("verilator build failed:\n" + r.stdout[-3000:] + r.stderr[-3000:])

    # ---- requests ----
    def make_requests(self, A, W, mode=MODE_NONE, site=0, cycle=0) -> np.ndarray:
        """A: (M, N, K), W: (M, K, N) integer arrays; mode/site/cycle scalars or length-M arrays."""
        A = np.asarray(A)
        W = np.asarray(W)
        M = A.shape[0]
        req = np.zeros((M, self.req_words), dtype=np.int32)
        req[:, 0] = mode
        req[:, 1] = site
        req[:, 2] = cycle
        req[:, 3:3 + self.cfg.N * self.cfg.K] = A.reshape(M, -1)
        req[:, 3 + self.cfg.N * self.cfg.K:] = W.reshape(M, -1)
        return req

    def run(self, req: np.ndarray, chunk: int = 200_000) -> np.ndarray:
        req = np.ascontiguousarray(req, dtype=np.int32)
        outs = []
        for s in range(0, len(req), chunk):
            part = req[s:s + chunk]
            r = subprocess.run([str(self.exe)], input=part.tobytes(), capture_output=True)
            if r.returncode != 0:
                raise RuntimeError(f"simulator exited with {r.returncode}: {r.stderr[-500:]!r}")
            out = np.frombuffer(r.stdout, dtype=np.int32).reshape(-1, self.res_words)
            if len(out) != len(part):
                raise RuntimeError("simulator returned a short response")
            outs.append(out)
        return np.concatenate(outs) if outs else np.zeros((0, self.res_words), np.int32)
