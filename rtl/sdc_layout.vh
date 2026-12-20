// -----------------------------------------------------------------------------
// sdc_layout.vh - layout of the fault-injectable state of sdc_tile.
//
// Included INSIDE a module body, after the parameters N, K, DW, AW, CHK, WM, HC exist.
// Shared by the design and by the formal wrapper, so both number fault sites
// identically. The Python twin (sdcbench/model.py) re-derives the same layout
// independently, and tests/test_layout.py checks the two against each other.
//
// Fault sites are single state bits, numbered consecutively:
//   ACC  acc[i][j]      N*N*AW bits   partial-sum accumulators (datapath)
//   ACT  a_r[i][j]      N*N*DW bits   activation pipeline registers
//   WGT  w_r[i][j]      N*N*DW bits   weight pipeline registers
//   CTL  {done,busy,cnt} CW+2 bits    sequencer; HC=1 adds a second copy {done2,busy2,cnt2} and the sticky
//                                     control-error flag cerr: 2*(CW+2)+1 bits
//   CHK  checker predictor registers + alarm flag (CHK=3: p_acc, then p2_acc, then alarm)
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
localparam SZ_CTL1 = CW + 2;              // cnt[CW-1:0], busy, done
localparam SZ_CTL = (HC != 0) ? 2*SZ_CTL1 + 1 : SZ_CTL1;   // HC=1: then cnt2, busy2, done2, cerr
// scalar-checker weights 2^(RB*i) for WM >= 2 and the headroom they need (CKX bits)
//   WM 2: RB = 1             powers of two
//   WM 3: RB = DW            radix above one operand: no single-cycle operand error can cancel
//   WM 4: RB = DW + clog2K   radix above K operands: no persistent operand error can cancel
localparam RB     = (WM == 2) ? 1 : (WM == 3) ? DW : (WM == 4) ? DW + $clog2(K) : 0;
localparam CKX    = (CHK == 1 && WM >= 2) ? 2*RB*(N - 1) : (CHK == 3) ? RB*(N - 1) : 0;
localparam CKW    = AW + CKX;             // CHK=1 predictor width; CHK=3 width of each of its two predictors
localparam SZ_CHK = (CHK == 0) ? 0 : (CHK == 1) ? (CKW + 1) : (CHK == 3) ? (2*CKW + 1) : (2*N*AW + 1);
localparam OFF_ACC = 0;
localparam OFF_ACT = OFF_ACC + SZ_ACC;
localparam OFF_WGT = OFF_ACT + SZ_ACT;
localparam OFF_CTL = OFF_WGT + SZ_WGT;
localparam OFF_CHK = OFF_CTL + SZ_CTL;
localparam NSITES  = OFF_CHK + SZ_CHK;
localparam IDXW    = $clog2(NSITES);
localparam WD      = T + 4;               // watchdog: no done by cycle WD counts as a hang
