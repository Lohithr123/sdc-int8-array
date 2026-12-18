// Verilator harness for sdc_tile. Reads binary requests on stdin, writes results to stdout.
//
// request  (int32 x (3 + N*K + K*N)): mode, site, cycle, A[N*K] row-major, W[K*N] row-major
//   mode: -1 no fault | 0 bit flip at the edge ending `cycle` | 1 stuck-at-0 | 2 stuck-at-1 (held)
// response (int32 x (3 + N*N)): done, alarm, cycle_done (-1 on hang), C[N*N] row-major (signed AW)
//
// Protocol (mirrored by sdcbench/model.py::run_tile): reset, start edge, then per cycle c = 0,1,..:
// sample if done is high, give up at c == WD, else clock one edge with the fault control for c.
#include "Vsdc_tile.h"
#include "verilated.h"

#include <cstdint>
#include <cstdio>
#include <type_traits>
#include <vector>

#ifndef CFG_N
#error "build through sdcbench/sim.py (defines CFG_N, CFG_K, CFG_DW, CFG_AW, CFG_WD)"
#endif
static constexpr int N = CFG_N, K = CFG_K, DW = CFG_DW, AW = CFG_AW, WDOG = CFG_WD;
static constexpr int A_BITS = N * K * DW, W_BITS = K * N * DW, C_BITS = N * N * AW;

template <typename P> static void set_port(P& p, const std::vector<uint32_t>& w, int nbits) {
    if constexpr (std::is_arithmetic<P>::value) {
        uint64_t v = w[0];
        if (nbits > 32) v |= (uint64_t)w[1] << 32;
        p = (P)v;
    } else {
        for (int i = 0; i < (nbits + 31) / 32; i++) p[i] = w[i];
    }
}
template <typename P> static void get_port(const P& p, std::vector<uint32_t>& w, int nbits) {
    if constexpr (std::is_arithmetic<P>::value) {
        uint64_t v = (uint64_t)p;
        w[0] = (uint32_t)v;
        if (nbits > 32) w[1] = (uint32_t)(v >> 32);
    } else {
        for (int i = 0; i < (nbits + 31) / 32; i++) w[i] = p[i];
    }
}
static void put_field(std::vector<uint32_t>& w, int pos, int width, uint32_t v) {
    for (int b = 0; b < width; b++)
        if ((v >> b) & 1u) w[(pos + b) / 32] |= 1u << ((pos + b) % 32);
}
static uint32_t get_field(const std::vector<uint32_t>& w, int pos, int width) {
    uint32_t v = 0;
    for (int b = 0; b < width; b++) v |= ((w[(pos + b) / 32] >> ((pos + b) % 32)) & 1u) << b;
    return v;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vsdc_tile* top = new Vsdc_tile;
    const int REQ = 3 + N * K + K * N, RES = 3 + N * N;
    std::vector<int32_t> req(REQ), res(RES);
    std::vector<uint32_t> aw((A_BITS + 31) / 32 + 2), ww((W_BITS + 31) / 32 + 2), cw((C_BITS + 31) / 32 + 2);
    auto tick = [&]() { top->clk = 0; top->eval(); top->clk = 1; top->eval(); };

    top->clk = 0; top->rst_n = 1; top->start = 0; top->fi_en = 0; top->fi_mode = 0; top->fi_idx = 0;
    top->eval();
    while (fread(req.data(), sizeof(int32_t), REQ, stdin) == (size_t)REQ) {
        const int mode = req[0];
        const uint32_t site = (uint32_t)req[1];
        const int cyc = req[2];
        std::fill(aw.begin(), aw.end(), 0u);
        std::fill(ww.begin(), ww.end(), 0u);
        for (int i = 0; i < N; i++)
            for (int k = 0; k < K; k++)
                put_field(aw, (i * K + k) * DW, DW, (uint32_t)req[3 + i * K + k]);
        for (int k = 0; k < K; k++)
            for (int j = 0; j < N; j++)
                put_field(ww, (k * N + j) * DW, DW, (uint32_t)req[3 + N * K + k * N + j]);

        top->fi_en = 0; top->fi_mode = 0; top->fi_idx = site; top->start = 0;
        top->rst_n = 0; tick(); top->rst_n = 1;
        set_port(top->a_flat, aw, A_BITS);
        set_port(top->w_flat, ww, W_BITS);
        top->start = 1; tick(); top->start = 0;

        int c = 0, done = 0, alarm = 0, cdone = -1;
        for (;;) {
            if (top->done_o) { done = 1; alarm = top->alarm_o; cdone = c; break; }
            if (c >= WDOG) break;
            int fen = 0;
            if (mode == 0) fen = (c == cyc);
            else if (mode > 0) fen = 1;
            top->fi_en = fen;
            top->fi_mode = mode < 0 ? 0 : mode;
            tick();
            c++;
        }
        top->fi_en = 0;
        res[0] = done; res[1] = alarm; res[2] = cdone;
        for (int i = 3; i < RES; i++) res[i] = 0;
        if (done) {
            std::fill(cw.begin(), cw.end(), 0u);
            get_port(top->c_flat, cw, C_BITS);
            for (int e = 0; e < N * N; e++) {
                uint32_t v = get_field(cw, e * AW, AW);
                int32_t s = (AW == 32) ? (int32_t)v : (int32_t)((v ^ (1u << (AW - 1))) - (1u << (AW - 1)));
                res[3 + e] = s;
            }
        }
        fwrite(res.data(), sizeof(int32_t), RES, stdout);
    }
    fflush(stdout);
    delete top;
    return 0;
}
