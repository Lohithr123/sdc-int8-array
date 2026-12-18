// -----------------------------------------------------------------------------
// sdc_layout.vh - layout of the fault-injectable state of sdc_tile.
//
// Included INSIDE a module body, after the parameters N, K, DW, AW, CHK exist.
// Shared by the design and by the formal wrapper, so both number fault sites
// identically. The Python twin (sdcbench/model.py) re-derives the same layout
// independently, and tests/test_layout.py checks the two against each other.
//
// Fault sites are single state bits, numbered consecutively:
//   ACC  acc[i][j]      N*N*AW bits   partial-sum accumulators (datapath)
//   ACT  a_r[i][j]      N*N*DW bits   activation pipeline registers
//   WGT  w_r[i][j]      N*N*DW bits   weight pipeline registers
//   CTL  {done,busy,cnt} CW+2 bits    sequencer
//   CHK  checker predictor registers + alarm flag
//
// The input buffers a_buf / w_buf are NOT fault sites: they are assumed to sit
// in ECC-protected memory (see docs/THREAT_MODEL.md).
// -----------------------------------------------------------------------------
localparam T      = K + 2*N - 2;          // compute cycles: cnt = 0 .. T-1
localparam CW     = $clog2(T + 2);        // counter width; cnt reaches T in the check cycle
localparam NPE    = N*N;
localparam SZ_ACC = NPE*AW;
localparam SZ_ACT = NPE*DW;
localparam SZ_WGT = NPE*DW;
localparam SZ_CTL = CW + 2;               // cnt[CW-1:0], busy, done
localparam SZ_CHK = (CHK == 0) ? 0 : (CHK == 1) ? (AW + 1) : (2*N*AW + 1);
localparam OFF_ACC = 0;
localparam OFF_ACT = OFF_ACC + SZ_ACC;
localparam OFF_WGT = OFF_ACT + SZ_ACT;
localparam OFF_CTL = OFF_WGT + SZ_WGT;
localparam OFF_CHK = OFF_CTL + SZ_CTL;
localparam NSITES  = OFF_CHK + SZ_CHK;
localparam IDXW    = $clog2(NSITES);
localparam WD      = T + 4;               // watchdog: no done by cycle WD counts as a hang
