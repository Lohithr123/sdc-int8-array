// -----------------------------------------------------------------------------
// Error-form lemma (week 3): for ONE concrete fault (site FIDX, cycle FCYC, mode MODE) in an
// activation or weight pipeline register, the faulty tile's output equals the matrix product
// with the corrupted operand values substituted in exactly the processing elements that consume
// them. Operands A, W stay symbolic. Nothing about the checker is assumed or checked here.
//
//   ACT site a_r[i][j] bit b  -> only PEs (i, j') with j' > j see a changed activation
//   WGT site w_r[i][j] bit b  -> only PEs (i', j) with i' > i see a changed weight
//   flip at the edge ending cycle c: one value changes, index k0 = c - i - j (none if out of range)
//   stuck-at (held from c = 0):     every value through the register has bit b forced
//
// Edge protocol and sampling are those of sdc_tile_fv.v.
// -----------------------------------------------------------------------------
`default_nettype none
module sdc_errform_fv #(
    parameter N = 4, parameter K = 4, parameter DW = 8, parameter AW = 32,
    parameter CHK = 1, parameter WM = 3, parameter HC = 0, parameter RC = 0,
    parameter MODE = 0,          // 0 flip at the edge ending cycle fcyc, 1 stuck-at-0, 2 stuck-at-1
    parameter CTRL = 0           // 1: a deliberately wrong expectation (flips land one operand later) - must fail
) (
    input wire clk
);
`include "sdc_layout.vh"

    (* anyconst *) wire [N*K*DW-1:0] a_flat;
    (* anyconst *) wire [K*N*DW-1:0] w_flat;
    // site and cycle: run_errform.py pins both to constants in each query, so every query is about
    // one concrete fault; the solver's constant propagation then removes the fault-selection logic
    (* anyconst *) wire [31:0]       fidx;
    (* anyconst *) wire [7:0]        fcyc;

    reg [7:0] tick = 8'd0;
    always @(posedge clk) if (tick != 8'hff) tick <= tick + 8'd1;
    wire       run   = (tick >= 8'd2);
    wire [7:0] c     = tick - 8'd2;
    wire       rst_n = (tick != 8'd0);
    wire       start = (tick == 8'd1);
    wire       fi_en = run && ((MODE == 0) ? (c == fcyc) : 1'b1);

    // ---- site decode ----
    wire        IS_ACT = (fidx >= OFF_ACT) && (fidx < OFF_ACT + SZ_ACT);
    wire        IS_WGT = (fidx >= OFF_WGT) && (fidx < OFF_WGT + SZ_WGT);
    wire [31:0] REL    = IS_ACT ? fidx - OFF_ACT : fidx - OFF_WGT;
    wire [31:0] FB     = REL % DW;                        // bit
    wire [31:0] FI_    = (REL / DW) / N;                  // register row i
    wire [31:0] FJ_    = (REL / DW) % N;                  // register column j
    wire signed [33:0] K0 = $signed({2'b00, fcyc}) - $signed({2'b00, FI_}) - $signed({2'b00, FJ_});  // operand index a flip lands on

    wire [DW-1:0] bmask = {{(DW-1){1'b0}}, 1'b1} << FB;
    function signed [DW-1:0] fx;                          // the corrupted operand value
        input signed [DW-1:0] x;
        begin
            if (MODE == 0)      fx = x ^ bmask;
            else if (MODE == 1) fx = x & ~bmask;
            else                fx = x |  bmask;
        end
    endfunction

    // ---- expected output: the product with the corrupted operands substituted ----
    // Products go through sdc_mul, the same module the PEs use, so the lemma holds for whatever
    // function sdc_mul computes (run_errform.py makes it an arbitrary function with f(x,0)=f(0,y)=0).
    reg [N*N*AW-1:0] goldf;
    wire [N*N*K*2*DW-1:0] prods;
    genvar ei, ej, ek;
    generate
        for (ei = 0; ei < N; ei = ei + 1) begin : g_ei
            for (ej = 0; ej < N; ej = ej + 1) begin : g_ej
                for (ek = 0; ek < K; ek = ek + 1) begin : g_ek
                    wire signed [DW-1:0] a0 = a_flat[(ei*K + ek)*DW +: DW];
                    wire signed [DW-1:0] w0 = w_flat[(ek*N + ej)*DW +: DW];
                    wire hit_a = IS_ACT && (FI_ == ei) && (ej > FJ_) && (MODE != 0 || K0 + CTRL == ek);
                    wire hit_w = IS_WGT && (FJ_ == ej) && (ei > FI_) && (MODE != 0 || K0 + CTRL == ek);
                    wire signed [DW-1:0] av = hit_a ? fx(a0) : a0;
                    wire signed [DW-1:0] wv_ = hit_w ? fx(w0) : w0;
                    sdc_mul #(.W(DW)) u_gm (.a(av), .b(wv_), .p(prods[((ei*N + ej)*K + ek)*2*DW +: 2*DW]));
                end
            end
        end
    endgenerate
    reg signed [AW-1:0] gsum;
    integer gi, gj, gk;
    always @* begin
        goldf = {N*N*AW{1'b0}};
        gsum = 0;
        for (gi = 0; gi < N; gi = gi + 1)
            for (gj = 0; gj < N; gj = gj + 1) begin
                gsum = 0;
                for (gk = 0; gk < K; gk = gk + 1)
                    gsum = gsum + $signed(prods[((gi*N + gj)*K + gk)*2*DW +: 2*DW]);
                goldf[(gi*N + gj)*AW +: AW] = gsum;
            end
    end

    wire busy_o, done_o, alarm_o;
    wire [N*N*AW-1:0] c_flat;
    sdc_tile #(.N(N), .K(K), .DW(DW), .AW(AW), .CHK(CHK), .WM(WM), .HC(HC), .RC(RC), .FI(1)) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .a_flat(a_flat), .w_flat(w_flat),
        .busy_o(busy_o), .done_o(done_o), .alarm_o(alarm_o), .c_flat(c_flat),
        .fi_en(fi_en), .fi_mode(MODE[1:0]), .fi_idx(fidx));

    reg seen = 1'b0;
    always @(posedge clk) if (run && done_o) seen <= 1'b1;
    wire samp = run && (c <= WD) && done_o && !seen;

    always @* begin
        assume (IS_ACT || IS_WGT);
        if (MODE == 0) assume (fcyc < T);
        if (samp) assert (c == T + 1);                    // control is untouched: done on time
        if (samp) assert (c_flat == goldf);
        if (run && c == WD) assert (seen || done_o);
    end
endmodule
`default_nettype wire
