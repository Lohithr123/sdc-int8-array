"""Configuration and fault-site layout of the sdc_tile design.

The layout is derived here independently of rtl/sdc_layout.vh; tests/test_layout.py
checks that the two agree (via the formal/lint toolchain's own elaboration).
"""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil, log2

CLASSES = ("ACC", "ACT", "WGT", "CTL", "CHK")
MODE_NONE, MODE_FLIP, MODE_SA0, MODE_SA1 = -1, 0, 1, 2


def clog2(x: int) -> int:
    """Verilog $clog2."""
    return 0 if x <= 1 else int(ceil(log2(x)))


@dataclass(frozen=True)
class Cfg:
    N: int = 4          # array dimension
    K: int = 4          # reduction length of one tile
    DW: int = 8         # operand width (signed)
    AW: int = 32        # accumulator width (signed, wrapping)
    CHK: int = 2        # 0 none, 1 light scalar ABFT, 2 full row+column ABFT
    WM: int = 0         # checksum weights: 0 ones, 1 odd weights 2i+1

    def __post_init__(self):
        if self.AW < 2 * self.DW:
            raise ValueError("AW must be >= 2*DW")
        if self.AW > 32:
            raise ValueError("the simulation harness supports AW <= 32")
        if self.DW > 16:
            raise ValueError("the simulation harness supports DW <= 16")

    # ---- derived layout (mirror of rtl/sdc_layout.vh) ----
    @property
    def T(self) -> int:
        return self.K + 2 * self.N - 2

    @property
    def CW(self) -> int:
        return clog2(self.T + 2)

    @property
    def WD(self) -> int:
        return self.T + 4

    @property
    def sizes(self) -> dict:
        n, dw, aw = self.N, self.DW, self.AW
        chk = 0 if self.CHK == 0 else (aw + 1 if self.CHK == 1 else 2 * n * aw + 1)
        return {"ACC": n * n * aw, "ACT": n * n * dw, "WGT": n * n * dw, "CTL": self.CW + 2, "CHK": chk}

    @property
    def offsets(self) -> dict:
        off, o = {}, 0
        for c in CLASSES:
            off[c] = o
            o += self.sizes[c]
        return off

    @property
    def nsites(self) -> int:
        return sum(self.sizes.values())

    def weight(self, x: int) -> int:
        return 1 if self.WM == 0 else 2 * x + 1

    def tag(self) -> str:
        return f"N{self.N}_K{self.K}_DW{self.DW}_AW{self.AW}_CHK{self.CHK}_WM{self.WM}"

    def decode(self, idx: int) -> tuple[str, str, int]:
        """site index -> (class, register name incl. element, bit)."""
        n, dw, aw = self.N, self.DW, self.AW
        off, sz = self.offsets, self.sizes
        for c in CLASSES:
            if off[c] <= idx < off[c] + sz[c]:
                r = idx - off[c]
                break
        else:
            raise ValueError(f"site {idx} out of range (nsites={self.nsites})")
        if c == "ACC":
            e, b = divmod(r, aw)
            return c, f"acc[{e // n}][{e % n}]", b
        if c == "ACT":
            e, b = divmod(r, dw)
            return c, f"a_r[{e // n}][{e % n}]", b
        if c == "WGT":
            e, b = divmod(r, dw)
            return c, f"w_r[{e // n}][{e % n}]", b
        if c == "CTL":
            if r < self.CW:
                return c, "cnt", r
            return c, ("busy" if r == self.CW else "done"), 0
        # CHK
        if self.CHK == 1:
            return (c, "p_acc", r) if r < aw else (c, "alarm_r", 0)
        if r < n * aw:
            e, b = divmod(r, aw)
            return c, f"pr_acc[{e}]", b
        if r < 2 * n * aw:
            e, b = divmod(r - n * aw, aw)
            return c, f"pc_acc[{e}]", b
        return c, "alarm_r", 0

    def sites_of(self, cls: str) -> range:
        o = self.offsets[cls]
        return range(o, o + self.sizes[cls])
