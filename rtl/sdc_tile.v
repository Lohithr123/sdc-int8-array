// -----------------------------------------------------------------------------
// sdc_tile - N x N output-stationary INT8 systolic tile with optional
// algorithm-based fault tolerance (ABFT) checksum checker and built-in
// single-fault injection hooks.
//
//   C = A * W        A: N x K (activations)   W: K x N (weights)
//   operands: signed DW bits; accumulators and C: signed AW bits, wrapping
//   (mod 2^AW), AW >= 2*DW.
//
// CHK = 0  no checker
// CHK = 1  "light" ABFT: one scalar check  sum_ij u_i v_j C_ij == (u'A)(Wv)
// CHK = 2  "full"  ABFT: per-row and per-column checks (Huang-Abraham style)
// WM  = 0  checksum weights u_i = v_j = 1;   WM = 1: u_i = 2i+1, v_j = 2j+1
// WM  = 2  (CHK=1 only) power-of-two weights u_i = 2^i, v_j = 2^j, checker CKW = AW + 2(N-1) bits
// WM  = 3  (CHK=1 only) radix weights u_i = 2^(DW*i), v_j = 2^(DW*j),
//          checker CKW = AW + 2*DW*(N-1) bits. Requires that no accumulator overflows AW
//          in a fault-free run (true for AW >= 2*DW + clog2(K) + 1).
// WM  = 4  (CHK=1 only) radix weights 2^(RB*i), RB = DW + clog2(K), checker CKW = AW + 2*RB*(N-1)
//          bits; same no-overflow condition. Also closes persistent (stuck-at) operand-register faults.
//          See docs/WEIGHTED_CHECKER.md for the argument.
// CHK = 3  dual radix scalar check (WM 2..4 give the radix 2^RB): two scalar checks, one weighted 2^(RB*j)
//          along columns (sum_ij 2^(RB*j) C_ij; catches errors confined to a row), one weighted 2^(RB*i) along
//          rows (catches errors confined to a column). Each predictor is AW + RB*(N-1) bits.
// FI  = 1  compile the fault-injection hooks (simulation, formal)
// FI  = 0  strip them (synthesis)
// OPT = 1  checker arithmetic at the widths its values need (default; same values as OPT = 0)
// OPT = 0  the week-2 reference: checker operand sums and products at full checker width
// RC  = 1  read-out check: once done, the checker comparison (already computed every cycle) is also applied
//          combinationally to alarm_o, so the alarm reflects the accumulators as they are read, not only as they
//          were in the check cycle. Closes the post-check accumulator escape; no new state.
// HC  = 1  hardened sequencer: a second, independent copy of {cnt, busy, done} is compared with the first
//          every cycle; any difference sets a sticky flag and forces done_o and alarm_o high at once
//          (fail-stop), so a control fault ends the run with an alarm instead of a silent or hung result.
//
// Timeline (cycle c counted from the first cycle after the start edge):
//   c = 0 .. T-1   compute      (T = K + 2N - 2)
//   c = T          check cycle  alarm_r <= mismatch, done <= 1
//   c = T+1        done is visible; the consumer samples C and alarm here
//
// Fault model (when FI = 1): ONE state bit selected by fi_idx is
//   fi_mode 0: flipped at the clock edge ending the cycle where fi_en is high
//   fi_mode 1: stuck at 0 while fi_en is high (hold fi_en high for permanent)
//   fi_mode 2: stuck at 1 while fi_en is high
// applied to the register's next-state value.
// -----------------------------------------------------------------------------
`default_nettype none
module sdc_tile #(
    parameter N   = 4,
    parameter K   = 4,
    parameter DW  = 8,
    parameter AW  = 32,
    parameter CHK = 2,
    parameter WM  = 0,
    parameter FI  = 1,
    parameter OPT = 1,
    parameter HC  = 0,
    parameter RC  = 0
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                start,
    input  wire [N*K*DW-1:0]   a_flat,    // A[i][k] at bits ((i*K+k)*DW +: DW)
    input  wire [K*N*DW-1:0]   w_flat,    // W[k][j] at bits ((k*N+j)*DW +: DW)
    output wire                busy_o,
    output wire                done_o,
    output wire                alarm_o,
    output wire [N*N*AW-1:0]   c_flat,    // C[i][j] at bits ((i*N+j)*AW +: AW)
    input  wire                fi_en,
    input  wire [1:0]          fi_mode,
    input  wire [31:0]         fi_idx
);
`include "sdc_layout.vh"

    // checker operand-sum widths. A sum of operands times weights fits DW + clog2(sum of weights)
    // signed bits; OPT = 0 keeps the full widths of the week-2 reference design.
    localparam SLOG1 = (WM == 0) ? $clog2(N) : (WM == 1) ? $clog2(N*N) : ((N == 1) ? 0 : RB*(N - 1) + 1);
    localparam SLOG2 = (WM == 0) ? $clog2(N) : $clog2(N*N);
    localparam SAW1  = (OPT != 0) ? DW + SLOG1 : CKW;     // CHK=1: sum_i u_i a_ik and sum_j v_j w_kj
    localparam SAW2  = (OPT != 0) ? DW + SLOG2 : AW;      // CHK=2: the row and column operand sums
    localparam GW    = AW + $clog2(N) + 1;                // CHK=1, WM>=2: one anti-diagonal; CHK=3: one row or column
    localparam SA0W  = DW + $clog2(N);                    // CHK=3: an unweighted operand sum

    // checksum weights (elaboration-time constants)
    function integer wgt;
        input integer x;
        begin wgt = (WM == 0) ? 1 : (2*x + 1); end
    endfunction
    // CKW-bit weights of the scalar (CHK=1) checker
    function [CKW-1:0] wv;
        input integer x;
        begin
            if (WM == 0)      wv = 1;
            else if (WM == 1) wv = 2*x + 1;
            else              wv = {{(CKW-1){1'b0}}, 1'b1} << (RB*x);
        end
    endfunction

    // ---------------- fault selection: one-hot over all sites ----------------
    wire [NSITES-1:0] fsel;
    generate
        if (FI != 0) begin : g_fsel
            assign fsel = fi_en ? ({{(NSITES-1){1'b0}}, 1'b1} << fi_idx) : {NSITES{1'b0}};
        end else begin : g_nofsel
            assign fsel = {NSITES{1'b0}};
        end
    endgenerate
    // padded copy so the mode-dependent checker slices below always exist
    localparam PADW = 2*N*AW + CKW + 2;
    wire [NSITES+PADW-1:0] fselp = {{PADW{1'b0}}, fsel};
`define FAPPLY(D, S) ((fi_mode == 2'd0) ? ((D) ^ (S)) : (fi_mode == 2'd1) ? ((D) & ~(S)) : ((D) | (S)))

    // ---------------- state ----------------
    reg [N*K*DW-1:0] a_buf;
    reg [K*N*DW-1:0] w_buf;
    reg [N*N*AW-1:0] acc;
    reg [N*N*DW-1:0] a_r, w_r;
    reg [CW-1:0]     cnt;
    reg              busy, done;
    reg [CW-1:0]     cnt2;               // HC=1: second copy of the sequencer
    reg              busy2, done2, cerr;
    reg [CKW-1:0]    p_acc;              // CHK=1 scalar predictor; CHK=3 column-weighted predictor (CKW bits)
    reg [CKW-1:0]    p2_acc;             // CHK=3 row-weighted predictor
    reg [N*AW-1:0]   pr_acc, pc_acc;     // CHK=2 row / column predictors
    reg              alarm_r;

    wire start_ok = start && !busy;
    wire in_chk   = busy && (cnt == T);
    wire en       = busy && (cnt < T);
    wire kv       = busy && (cnt < K);   // checker predictor lane active (uses cnt as k)

    // ---------------- edge feeds (skewed) ----------------
    wire [N*DW-1:0] edge_a, edge_w;
    genvar gi, gj;
    generate
        for (gi = 0; gi < N; gi = gi + 1) begin : g_ea
            /* verilator lint_off UNSIGNED */
            wire inr = en && (cnt >= gi) && ((cnt - gi) < K);
            /* verilator lint_on UNSIGNED */
            assign edge_a[gi*DW +: DW] = inr ? a_buf[(gi*K + (cnt - gi))*DW +: DW] : {DW{1'b0}};
        end
        for (gj = 0; gj < N; gj = gj + 1) begin : g_ew
            /* verilator lint_off UNSIGNED */
            wire inc = en && (cnt >= gj) && ((cnt - gj) < K);
            /* verilator lint_on UNSIGNED */
            assign edge_w[gj*DW +: DW] = inc ? w_buf[((cnt - gj)*N + gj)*DW +: DW] : {DW{1'b0}};
        end
    endgenerate

    // ---------------- processing elements ----------------
    wire [N*N*AW-1:0] acc_d;
    wire [N*N*DW-1:0] a_d, w_d;
    generate
        for (gi = 0; gi < N; gi = gi + 1) begin : g_row
            for (gj = 0; gj < N; gj = gj + 1) begin : g_pe
                wire signed [DW-1:0] ai;
                wire signed [DW-1:0] wi;
                if (gj == 0) begin : g_a0
                    assign ai = edge_a[gi*DW +: DW];
                end else begin : g_an
                    assign ai = a_r[(gi*N + gj - 1)*DW +: DW];
                end
                if (gi == 0) begin : g_w0
                    assign wi = edge_w[gj*DW +: DW];
                end else begin : g_wn
                    assign wi = w_r[((gi - 1)*N + gj)*DW +: DW];
                end
                wire signed [AW-1:0] accq = acc[(gi*N + gj)*AW +: AW];
                wire signed [2*DW-1:0] prod;          // exact product (sdc_mul below)
                sdc_mul #(.W(DW)) u_mul (.a(ai), .b(wi), .p(prod));
                wire signed [AW-1:0] accn = accq + prod;
                assign acc_d[(gi*N + gj)*AW +: AW] = start_ok ? {AW{1'b0}} : en ? accn : accq;
                assign a_d  [(gi*N + gj)*DW +: DW] = start_ok ? {DW{1'b0}} : en ? ai   : a_r[(gi*N + gj)*DW +: DW];
                assign w_d  [(gi*N + gj)*DW +: DW] = start_ok ? {DW{1'b0}} : en ? wi   : w_r[(gi*N + gj)*DW +: DW];
            end
        end
    endgenerate

    // ---------------- ABFT operands (from the ECC-protected buffers) ----------------
    //   sa[k] = sum_i u_i * A[i][k]        sw[k] = sum_j W[k][j] * v_j      (mod 2^AW)
    reg [K*SAW2-1:0] sa_v, sw_v;
    reg signed [SAW2-1:0] t_s;
    integer ii, jj, kk;
    always @* begin
        sa_v = {K*SAW2{1'b0}};
        sw_v = {K*SAW2{1'b0}};
        t_s  = 0;
        for (kk = 0; kk < K; kk = kk + 1) begin
            t_s = 0;
            for (ii = 0; ii < N; ii = ii + 1)
                t_s = t_s + wgt(ii) * $signed(a_buf[(ii*K + kk)*DW +: DW]);
            sa_v[kk*SAW2 +: SAW2] = t_s;
            t_s = 0;
            for (jj = 0; jj < N; jj = jj + 1)
                t_s = t_s + wgt(jj) * $signed(w_buf[(kk*N + jj)*DW +: DW]);
            sw_v[kk*SAW2 +: SAW2] = t_s;
        end
    end

    //   CHK=1 versions at CKW bits with the wv() weights
    reg [K*SAW1-1:0] sa1_v, sw1_v;
    reg signed [SAW1-1:0] t1, wq, xq;
    integer i1, j1, k1;
    always @* begin
        sa1_v = {K*SAW1{1'b0}};
        sw1_v = {K*SAW1{1'b0}};
        t1 = 0; wq = 0; xq = 0;
        for (k1 = 0; k1 < K; k1 = k1 + 1) begin
            t1 = 0;
            for (i1 = 0; i1 < N; i1 = i1 + 1) begin
                wq = wv(i1);
                xq = $signed(a_buf[(i1*K + k1)*DW +: DW]);
                t1 = t1 + wq * xq;
            end
            sa1_v[k1*SAW1 +: SAW1] = t1;
            t1 = 0;
            for (j1 = 0; j1 < N; j1 = j1 + 1) begin
                wq = wv(j1);
                xq = $signed(w_buf[(k1*N + j1)*DW +: DW]);
                t1 = t1 + wq * xq;
            end
            sw1_v[k1*SAW1 +: SAW1] = t1;
        end
    end

    // ---------------- ABFT actual sums (from the accumulators) and mismatch ----------------
    reg signed [CKW-1:0] s_tot1, wq2, xq2;
    reg signed [GW-1:0]  gd;
    integer ai1, aj1, ad1;
    always @* begin
        s_tot1 = 0; wq2 = 0; xq2 = 0; gd = 0;
        if (OPT != 0 && WM >= 2) begin
            // radix weights: u_i v_j = 2^(RB*(i+j)), so add each anti-diagonal at GW bits, then shift
            for (ad1 = 0; ad1 <= 2*N - 2; ad1 = ad1 + 1) begin
                gd = 0;
                for (ai1 = 0; ai1 < N; ai1 = ai1 + 1)
                    if (ad1 - ai1 >= 0 && ad1 - ai1 < N)
                        gd = gd + $signed(acc[(ai1*N + ad1 - ai1)*AW +: AW]);
                xq2 = gd;
                s_tot1 = s_tot1 + (xq2 <<< (RB*ad1));
            end
        end else begin
            for (ai1 = 0; ai1 < N; ai1 = ai1 + 1)
                for (aj1 = 0; aj1 < N; aj1 = aj1 + 1) begin
                    wq2 = wv(ai1) * wv(aj1);
                    xq2 = $signed(acc[(ai1*N + aj1)*AW +: AW]);
                    s_tot1 = s_tot1 + wq2 * xq2;
                end
        end
    end
    // CHK=3 actual sums: s3c = sum_j 2^(RB*j) (column j sum), s3r = sum_i 2^(RB*i) (row i sum), mod 2^CKW
    reg signed [CKW-1:0] s3c, s3r, x3;
    reg signed [GW-1:0]  g3;
    integer c3i, c3j;
    always @* begin
        s3c = 0; s3r = 0; x3 = 0; g3 = 0;
        for (c3j = 0; c3j < N; c3j = c3j + 1) begin
            g3 = 0;
            for (c3i = 0; c3i < N; c3i = c3i + 1)
                g3 = g3 + $signed(acc[(c3i*N + c3j)*AW +: AW]);
            x3 = g3;
            s3c = s3c + (x3 <<< (RB*c3j));
        end
        for (c3i = 0; c3i < N; c3i = c3i + 1) begin
            g3 = 0;
            for (c3j = 0; c3j < N; c3j = c3j + 1)
                g3 = g3 + $signed(acc[(c3i*N + c3j)*AW +: AW]);
            x3 = g3;
            s3r = s3r + (x3 <<< (RB*c3i));
        end
    end
    reg signed [AW-1:0] s_tot, s_one;
    reg [N*AW-1:0]      rsum_v, csum_v;
    reg                 mismatch;
    integer mi, mj;
    always @* begin
        s_tot  = 0;
        rsum_v = {N*AW{1'b0}};
        csum_v = {N*AW{1'b0}};
        for (mi = 0; mi < N; mi = mi + 1) begin
            s_one = 0;
            for (mj = 0; mj < N; mj = mj + 1)
                s_one = s_one + wgt(mj) * $signed(acc[(mi*N + mj)*AW +: AW]);
            rsum_v[mi*AW +: AW] = s_one;
            s_tot = s_tot + wgt(mi) * s_one;
        end
        for (mj = 0; mj < N; mj = mj + 1) begin
            s_one = 0;
            for (mi = 0; mi < N; mi = mi + 1)
                s_one = s_one + wgt(mi) * $signed(acc[(mi*N + mj)*AW +: AW]);
            csum_v[mj*AW +: AW] = s_one;
        end
        if (CHK == 0)      mismatch = 1'b0;
        else if (CHK == 1) mismatch = (s_tot1 != $signed(p_acc));
        else if (CHK == 3) mismatch = (s3c != $signed(p_acc)) || (s3r != $signed(p2_acc));
        else               mismatch = (rsum_v != pr_acc) || (csum_v != pc_acc);
    end

    // ---------------- predictor next-state (checker "MAC lanes") ----------------
    // OPT=1 selects column / row k = cnt of the buffers first and sums only that one; OPT=0 sums all K and selects
    reg signed [SAW2-1:0] sa_m, sw_m;
    reg signed [SAW1-1:0] sa1_m, sw1_m, q1;
    reg signed [SA0W-1:0] sa0_m, sw0_m;
    reg [CW-1:0]          kq;
    integer qi;
    always @* begin
        sa_m = 0; sw_m = 0; sa1_m = 0; sw1_m = 0; q1 = 0; sa0_m = 0; sw0_m = 0;
        kq = (cnt < K) ? cnt : {CW{1'b0}};
        for (qi = 0; qi < N; qi = qi + 1) begin
            sa_m  = sa_m  + wgt(qi) * $signed(a_buf[(qi*K + kq)*DW +: DW]);
            sw_m  = sw_m  + wgt(qi) * $signed(w_buf[(kq*N + qi)*DW +: DW]);
            q1    = wv(qi);
            sa1_m = sa1_m + q1 * $signed(a_buf[(qi*K + kq)*DW +: DW]);
            sw1_m = sw1_m + q1 * $signed(w_buf[(kq*N + qi)*DW +: DW]);
            sa0_m = sa0_m + $signed(a_buf[(qi*K + kq)*DW +: DW]);
            sw0_m = sw0_m + $signed(w_buf[(kq*N + qi)*DW +: DW]);
        end
    end
    wire signed [SAW2-1:0] sa_k  = (OPT != 0) ? sa_m  : sa_v[cnt*SAW2 +: SAW2];
    wire signed [SAW2-1:0] sw_k  = (OPT != 0) ? sw_m  : sw_v[cnt*SAW2 +: SAW2];
    wire signed [SAW1-1:0] sa1_k = (OPT != 0) ? sa1_m : sa1_v[cnt*SAW1 +: SAW1];
    wire signed [SAW1-1:0] sw1_k = (OPT != 0) ? sw1_m : sw1_v[cnt*SAW1 +: SAW1];
    reg [CKW-1:0]  p_d, p2_d;
    reg [N*AW-1:0] pr_d, pc_d;
    reg signed [AW-1:0] pt;
    integer pi_, pj_;
    always @* begin
        p_d  = p_acc;
        p2_d = p2_acc;
        pr_d = pr_acc;
        pc_d = pc_acc;
        pt   = 0;
        if (CHK == 1) begin
            if (start_ok)  p_d = {CKW{1'b0}};
            else if (kv)   p_d = $signed(p_acc) + sa1_k * sw1_k;
        end
        if (CHK == 3) begin
            if (start_ok) begin
                p_d  = {CKW{1'b0}};
                p2_d = {CKW{1'b0}};
            end else if (kv) begin
                p_d  = $signed(p_acc)  + sa0_m * sw1_m;   // (sum_i a_ik)(sum_j 2^(RB*j) w_kj)
                p2_d = $signed(p2_acc) + sa1_m * sw0_m;   // (sum_i 2^(RB*i) a_ik)(sum_j w_kj)
            end
        end
        if (CHK == 2) begin
            if (start_ok) begin
                pr_d = {N*AW{1'b0}};
                pc_d = {N*AW{1'b0}};
            end else if (kv) begin
                for (pi_ = 0; pi_ < N; pi_ = pi_ + 1) begin
                    pt = $signed(pr_acc[pi_*AW +: AW]) + $signed(a_buf[(pi_*K + cnt)*DW +: DW]) * sw_k;
                    pr_d[pi_*AW +: AW] = pt;
                end
                for (pj_ = 0; pj_ < N; pj_ = pj_ + 1) begin
                    pt = $signed(pc_acc[pj_*AW +: AW]) + sa_k * $signed(w_buf[(cnt*N + pj_)*DW +: DW]);
                    pc_d[pj_*AW +: AW] = pt;
                end
            end
        end
    end

    // ---------------- sequencer next-state ----------------
    wire [CW-1:0] cnt_d   = start_ok ? {CW{1'b0}} : busy ? (cnt + 1'b1) : cnt;
    wire          busy_d  = start_ok ? 1'b1 : in_chk ? 1'b0 : busy;
    wire          done_d  = start_ok ? 1'b0 : in_chk ? 1'b1 : done;
    wire          alarm_d = start_ok ? 1'b0 : in_chk ? mismatch : alarm_r;
    // second sequencer copy: the same equations on its own state only
    wire          start2  = start && !busy2;
    wire          in_chk2 = busy2 && (cnt2 == T);
    wire [CW-1:0] cnt2_d  = start2 ? {CW{1'b0}} : busy2 ? (cnt2 + 1'b1) : cnt2;
    wire          busy2_d = start2 ? 1'b1 : in_chk2 ? 1'b0 : busy2;
    wire          done2_d = start2 ? 1'b0 : in_chk2 ? 1'b1 : done2;
    wire          cmis    = (HC != 0) && ({done, busy, cnt} != {done2, busy2, cnt2});
    wire          cbad    = (HC != 0) && (cmis || cerr);
    wire          cerr_d  = start_ok ? 1'b0 : cbad;
    wire [SZ_CTL1-1:0] ctl1_d = {done_d, busy_d, cnt_d};
    wire [SZ_CTL-1:0] ctl_d;
    generate if (HC != 0) begin : g_hc
        assign ctl_d = {cerr_d, done2_d, busy2_d, cnt2_d, ctl1_d};
    end else begin : g_nohc
        assign ctl_d = ctl1_d;
    end endgenerate

    // ---------------- registers, with the single-fault hook on every next-state ----------------
    wire [SZ_CTL-1:0] ctl_f = `FAPPLY(ctl_d, fsel[OFF_CTL +: SZ_CTL]);
    wire [2*SZ_CTL1:0] ctl_fx = ctl_f;    // zero-extended so the HC=1 slices below also elaborate when HC=0
    always @(posedge clk) begin
        if (!rst_n) begin
            a_buf <= {N*K*DW{1'b0}};
            w_buf <= {K*N*DW{1'b0}};
            acc <= {N*N*AW{1'b0}};
            a_r <= {N*N*DW{1'b0}};
            w_r <= {N*N*DW{1'b0}};
            cnt <= {CW{1'b0}};
            busy <= 1'b0;
            done <= 1'b0;
            cnt2 <= {CW{1'b0}};
            busy2 <= 1'b0;
            done2 <= 1'b0;
            cerr <= 1'b0;
            p_acc <= {CKW{1'b0}};
            p2_acc <= {CKW{1'b0}};
            pr_acc <= {N*AW{1'b0}};
            pc_acc <= {N*AW{1'b0}};
            alarm_r <= 1'b0;
        end else begin
            if (start_ok) begin
                a_buf <= a_flat;
                w_buf <= w_flat;
            end
            acc  <= `FAPPLY(acc_d, fsel[OFF_ACC +: SZ_ACC]);
            a_r  <= `FAPPLY(a_d,   fsel[OFF_ACT +: SZ_ACT]);
            w_r  <= `FAPPLY(w_d,   fsel[OFF_WGT +: SZ_WGT]);
            cnt  <= ctl_f[CW-1:0];
            busy <= ctl_f[CW];
            done <= ctl_f[CW+1];
            if (HC != 0) begin
                cnt2  <= ctl_fx[SZ_CTL1 +: CW];
                busy2 <= ctl_fx[SZ_CTL1 + CW];
                done2 <= ctl_fx[SZ_CTL1 + CW + 1];
                cerr  <= ctl_fx[2*SZ_CTL1];
            end
            if (CHK == 1) begin
                p_acc   <= `FAPPLY(p_d, fselp[OFF_CHK +: CKW]);
                alarm_r <= `FAPPLY(alarm_d, fselp[OFF_CHK + CKW]);
            end
            if (CHK == 3) begin
                p_acc   <= `FAPPLY(p_d,  fselp[OFF_CHK +: CKW]);
                p2_acc  <= `FAPPLY(p2_d, fselp[OFF_CHK + CKW +: CKW]);
                alarm_r <= `FAPPLY(alarm_d, fselp[OFF_CHK + 2*CKW]);
            end
            if (CHK == 2) begin
                pr_acc  <= `FAPPLY(pr_d, fselp[OFF_CHK +: N*AW]);
                pc_acc  <= `FAPPLY(pc_d, fselp[OFF_CHK + N*AW +: N*AW]);
                alarm_r <= `FAPPLY(alarm_d, fselp[OFF_CHK + 2*N*AW]);
            end
        end
    end

    assign busy_o  = busy;
    assign done_o  = done | cbad;
    wire rc_alarm  = (RC != 0) && (CHK != 0) && done && mismatch;
    assign alarm_o = ((CHK == 0) ? 1'b0 : alarm_r) | rc_alarm | cbad;
    assign c_flat  = acc;
`undef FAPPLY
endmodule
// PE multiplier, a module of its own so that formal/run_errform.py can replace it with an arbitrary
// function (it writes formal/work/errform/sdc_mul_uf_DW*.v). Same logic as `ai * wi` at width AW >= 2*DW.
`ifndef SDC_MUL_UF
/* verilator lint_off DECLFILENAME */
module sdc_mul #(parameter W = 8) (
    input  wire signed [W-1:0]   a,
    input  wire signed [W-1:0]   b,
    output wire signed [2*W-1:0] p
);
    assign p = a * b;
endmodule
/* verilator lint_on DECLFILENAME */
`endif
`default_nettype wire
