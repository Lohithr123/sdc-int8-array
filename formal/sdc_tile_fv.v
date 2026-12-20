// -----------------------------------------------------------------------------
// Formal wrapper for sdc_tile: one symbolic single fault, symbolic operands.
//
// Edge protocol (identical to sim/harness.cpp and sdcbench/model.py):
//   tick 0 : reset edge            tick 1 : start edge
//   tick t>=2 : c = t-2 is the compute-cycle index seen by the consumer
//   consumer samples (C, alarm) at the first c <= WD with done==1; none => HANG
//
// Symbolic (solver-chosen, constant for the whole run): A, W, fault site, flip cycle.
// Parameters:
//   CLS  fault-site class: 0 ACC, 1 ACT, 2 WGT, 3 CTL, 4 CHK, 5 all sites
//   MODE 0 single bit-flip at edge ending cycle fcyc | 1 stuck-at-0 | 2 stuck-at-1 (from c=0)
//   FWIN flip-cycle window: 0 compute cycles c<T | 1 the check cycle c=T only | 2 c<=T
//   PROP 0 safety: first sample is correct OR alarm is raised   (no silent data corruption)
//        1 liveness: done is seen by c = WD                      (no hang / DUE)
//        2 coverage: the SDC condition itself is reachable (a witness exists)
// -----------------------------------------------------------------------------
`default_nettype none
module sdc_tile_fv #(
    parameter N = 2, parameter K = 2, parameter DW = 4, parameter AW = 8,
    parameter CHK = 1, parameter WM = 0, parameter HC = 0, parameter RC = 0,
    parameter CLS = 5, parameter MODE = 0, parameter FWIN = 0, parameter PROP = 0
) (
    input wire clk
);
`include "sdc_layout.vh"

    (* anyconst *) wire [N*K*DW-1:0] a_flat;
    (* anyconst *) wire [K*N*DW-1:0] w_flat;
    (* anyconst *) wire [31:0]       fidx;
    (* anyconst *) wire [7:0]        fcyc;

    reg [7:0] tick = 8'd0;
    always @(posedge clk) if (tick != 8'hff) tick <= tick + 8'd1;

    wire       run   = (tick >= 8'd2);
    wire [7:0] c     = tick - 8'd2;
    wire       rst_n = (tick != 8'd0);
    wire       start = (tick == 8'd1);
    wire       fi_en = run && ((MODE == 0) ? (c == fcyc) : 1'b1);

    // ---- fault-site restriction by class ----
    localparam integer LO = (CLS == 0) ? OFF_ACC : (CLS == 1) ? OFF_ACT : (CLS == 2) ? OFF_WGT :
                            (CLS == 3) ? OFF_CTL : (CLS == 4) ? OFF_CHK : 0;
    localparam integer SZ = (CLS == 0) ? SZ_ACC  : (CLS == 1) ? SZ_ACT  : (CLS == 2) ? SZ_WGT  :
                            (CLS == 3) ? SZ_CTL  : (CLS == 4) ? SZ_CHK  : NSITES;
    always @* begin
        assume (SZ > 0);
        assume (fidx >= LO);
        assume (fidx < LO + SZ);
        if (FWIN == 0)      assume (fcyc <  T);   // flips during compute
        else if (FWIN == 1) assume (fcyc == T);   // flip at the edge that ends the check cycle
        else                assume (fcyc <= T);
    end

    // ---- golden C = A*W (mod 2^AW) ----
    reg signed [AW-1:0] gsum;
    reg [N*N*AW-1:0]    gold;
    integer gi, gj, gk;
    always @* begin
        gold = {N*N*AW{1'b0}};
        gsum = 0;
        for (gi = 0; gi < N; gi = gi + 1)
            for (gj = 0; gj < N; gj = gj + 1) begin
                gsum = 0;
                for (gk = 0; gk < K; gk = gk + 1)
                    gsum = gsum + $signed(a_flat[(gi*K + gk)*DW +: DW]) * $signed(w_flat[(gk*N + gj)*DW +: DW]);
                gold[(gi*N + gj)*AW +: AW] = gsum;
            end
    end

    // ---- design under verification ----
    wire busy_o, done_o, alarm_o;
    wire [N*N*AW-1:0] c_flat;
    sdc_tile #(.N(N), .K(K), .DW(DW), .AW(AW), .CHK(CHK), .WM(WM), .HC(HC), .RC(RC), .FI(1)) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .a_flat(a_flat), .w_flat(w_flat),
        .busy_o(busy_o), .done_o(done_o), .alarm_o(alarm_o), .c_flat(c_flat),
        .fi_en(fi_en), .fi_mode(MODE[1:0]), .fi_idx(fidx));

    // ---- consumer: samples at the first done within the watchdog window ----
    reg seen = 1'b0;
    always @(posedge clk) if (run && done_o) seen <= 1'b1;
    wire inwin = run && (c <= WD);
    wire samp  = inwin && done_o && !seen;
    wire sdc   = samp && !alarm_o && (c_flat != gold);

    always @* begin
        if (PROP == 0) assert (!sdc);
        if (PROP == 1) if (inwin && c == WD) assert (seen || done_o);
        if (PROP == 2) cover (sdc);
    end
    // sanity witnesses (reachable in any non-vacuous run)
    always @* if (PROP == 0) begin
        cover (samp && !alarm_o && c_flat == gold);   // benign fault exists
        cover (samp &&  alarm_o && c_flat != gold);   // detected fault exists
    end
endmodule
`default_nettype wire
