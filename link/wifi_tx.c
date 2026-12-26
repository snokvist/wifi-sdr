/* One 802.11a frame at quarter clock (5 MS/s) as int16 I, Q at the card's rate: what wifi_np.frame() plus the shaping filter compute, in C.
 * Build: cc -O3 -fno-math-errno -fassociative-math -fno-signed-zeros -fno-trapping-math -shared -fPIC -o wifi_tx.so wifi_tx.c -lm   (no -ffast-math: it would change the whole process)
 * Used through wifi_c.py. No global state that changes after wtx_init(), so calls from several threads are fine. */
#include <math.h>
#include <stdint.h>
#include <string.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "the coder takes its bits from the bytes of 64-bit words"
#endif
#define MAXPSDU 2400
#define MAXSYM 410                                   /* 2400 bytes with 48 data bits a symbol: 401 */
typedef struct { float r, i; } cf;
static const struct { uint8_t rate[4], bpsc; short nd; uint8_t punct; } M[4] = { {{0,1,0,1},2,48,0}, {{0,1,1,1},2,72,1}, {{1,0,0,1},4,96,0}, {{1,0,1,1},4,144,1} };
static uint8_t POL[127], CONV[128]; static uint32_t CRC[256]; static cf TW[32]; static uint8_t REV[64], BIN[48]; static short IL[3][192]; static uint16_t SRC[4][192]; static uint8_t SCR[127][24]; static cf STF[64], LTF[64];
static const uint8_t ADR[18] = {0x42,0x42,0x42,0x42,0x42,0x42, 0x57,0x42,0x75,0x05,0xd6,0x00, 0x57,0x42,0x75,0x05,0xd6,0x00};

static void ifft64(cf *x)                            /* sum of X[k] e^(+j 2 pi k n / 64), scaled for 52 carriers of power 1 */
{
    cf t[64]; const float g = 1 / sqrtf(52);
    for (int i = 0; i < 64; i++) { t[REV[i]].r = x[i].r * g; t[REV[i]].i = x[i].i * g; }
    for (int h = 1; h < 64; h *= 2) for (int a = 0; a < 64; a += 2 * h) for (int k = 0; k < h; k++) {
        cf w = TW[k * (32 / h)], *p = t + a + k, *q = p + h; float r = q->r * w.r - q->i * w.i, i = q->r * w.i + q->i * w.r;
        q->r = p->r - r; q->i = p->i - i; p->r += r; p->i += i; }
    memcpy(x, t, sizeof t);
}
static void lfsr(unsigned s, uint8_t *o) { for (int i = 0; i < 127; i++) { unsigned b = (s >> 6 ^ s >> 3) & 1; o[i] = b; s = (s << 1 | b) & 127; } }
void wtx_init(void)
{
    static const int8_t L[53] = {1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,0,1,-1,-1,1,1,-1,1,-1,1,-1,-1,-1,-1,-1,1,1,-1,-1,1,-1,1,-1,1,1,1,1};
    static const int8_t Sk[12] = {-24,-20,-16,-12,-8,-4,4,8,12,16,20,24}, Ss[12] = {1,-1,1,-1,-1,1,-1,-1,1,1,1,1};
    lfsr(127, POL);
    for (int s = 0; s < 128; s++) CONV[s] = __builtin_parity(s & 0x6d) | __builtin_parity(s & 0x4f) << 1;      /* bit d = input d bits ago: 0,2,3,5,6 and 0,1,2,3,6 */
    for (unsigned i = 0; i < 256; i++) { uint32_t c = i; for (int k = 0; k < 8; k++) c = c >> 1 ^ (c & 1 ? 0xedb88320u : 0); CRC[i] = c; }
    for (int i = 0; i < 32; i++) TW[i] = (cf){ (float)cos(2 * M_PI * i / 64), (float)sin(2 * M_PI * i / 64) };
    for (int i = 0; i < 64; i++) { int r = 0; for (int b = 0; b < 6; b++) r |= (i >> b & 1) << (5 - b); REV[i] = r; }
    for (int k = -26, n = 0; k <= 26; k++) if (k && k != 7 && k != -7 && k != 21 && k != -21) BIN[n++] = k & 63;
    for (int t = 0, bp = 1; t < 3; t++, bp *= 2) { int n = 48 * bp, s = bp > 1 ? bp / 2 : 1; for (int k = 0; k < n; k++) { int i = n / 16 * (k % 16) + k / 16; IL[t][k] = s * (i / s) + (i + n - 16 * i / n) % s; } }
    for (int m = 0; m < 4; m++) for (int i = 0, k = 0; i < M[m].nd; i++) {                      /* where a carrier's bits come from: bit I of the first (0) or second (192) output of the code */
        int ph = M[m].punct ? i % 3 : 0; const short *il = IL[M[m].bpsc / 2];                   /* rate 3/4: of 6 coded bits 0, 1, 2 and 5 go out */
        if (ph != 2) SRC[m][il[k++]] = i;
        if (ph != 1) SRC[m][il[k++]] = 192 + i; }
    for (int s = 1; s < 128; s++) { uint8_t b[127]; lfsr(s, b); memset(SCR[s - 1], 0, 24); for (int i = 0; i < 127 + 8 * 8; i++) SCR[s - 1][i >> 3] |= b[i % 127] << (i & 7); }
    memset(STF, 0, sizeof STF); memset(LTF, 0, sizeof LTF); const float a = sqrtf(13 / 6.f);
    for (int k = 0; k < 12; k++) STF[Sk[k] & 63] = (cf){ a * Ss[k], a * Ss[k] };
    for (int k = 0; k < 53; k++) LTF[(k - 26) & 63].r = L[k];
    ifft64(STF); ifft64(LTF);
}
static cf *symbol(cf *o, cf *X, int n)               /* X: 64 bins with the data in it; pilots, transform, prefix */
{
    float p = 1 - 2 * POL[n % 127]; X[43].r = X[57].r = X[7].r = p; X[21].r = -p; X[43].i = X[57].i = X[7].i = X[21].i = 0;
    ifft64(X); memcpy(o, X + 48, 16 * sizeof(cf)); memcpy(o + 16, X, 64 * sizeof(cf)); return o + 80;
}
int wtx_samples(int n, int mcs) { return mcs < 0 || mcs > 3 || n < 0 || n + 28 > MAXPSDU ? -1 : 400 + 80 * ((22 + 8 * (n + 28) + M[mcs].nd - 1) / M[mcs].nd); }
/* the frame at 5 MS/s into O (wtx_samples() long), rms RMS */
int wtx_base(const uint8_t *pay, int n, int seq, int seed, int mcs, float rms, cf *o0)
{
    int total = wtx_samples(n, mcs); if (total < 0 || seed < 1 || seed > 127) return -1;
    uint8_t d[MAXPSDU] = {8, 0, 0, 0}, b; int len = n + 28, bp = M[mcs].bpsc, nd = M[mcs].nd, ns = (total - 400) / 80, sh = 0; cf *o = o0, X[64];
    memcpy(d + 4, ADR, 18); d[22] = seq << 4; d[23] = seq >> 4; memcpy(d + 24, pay, n); uint32_t r = ~0u; for (int i = 0; i < len - 4; i++) r = CRC[(r ^ d[i]) & 255] ^ r >> 8;
    r = ~r; for (int i = 0; i < 4; i++) d[len - 4 + i] = r >> 8 * i;
    for (int k = 0; k < 10; k++, o += 16) memcpy(o, STF, 16 * sizeof(cf));
    memcpy(o, LTF + 32, 32 * sizeof(cf)); memcpy(o + 32, LTF, sizeof LTF); memcpy(o + 96, LTF, sizeof LTF); o += 160;
    uint32_t sig = 0; for (int i = 0; i < 4; i++) sig |= M[mcs].rate[i] << i;
    sig |= (uint32_t)len << 5; sig |= __builtin_parity(sig) << 17;
    memset(X, 0, sizeof X); for (int i = 0; i < 24; i++) { sh = (sh << 1 | (sig >> i & 1)) & 127; b = CONV[sh]; X[BIN[IL[0][2 * i]]].r = 2 * (b & 1) - 1; X[BIN[IL[0][2 * i + 1]]].r = 2 * (b >> 1) - 1; }
    o = symbol(o, X, 0);
    /* The data field: 16 zeros, the bytes, 6 zeros, filled up; scrambled; coded, 64 bits at a time (bit I of a word is the I-th to go, so "D bits ago" is a shift by D up). Bit by bit this took a
     * J4125 up to 1.1 ms for 1400 bytes. */
    enum { WORDS = MAXSYM * 48 / 64 + 4 }; uint64_t in[WORDS], co[2][WORDS]; const int nb = ns * nd, nw = (nb + 63) / 64, tail = 16 + 8 * len; uint8_t *y = (uint8_t *)in;
    memset(in, 0, sizeof in); memcpy(y + 2, d, len);
    for (int w = 0, at = 0; w < nw; w++) { uint64_t v = 0, z; memcpy(&z, SCR[seed - 1] + (at >> 3), 8); v = z >> (at & 7); if (at & 7) v |= (uint64_t)SCR[seed - 1][(at >> 3) + 8] << (64 - (at & 7)); in[w] ^= v; at += 64; if (at >= 127) at -= 127; }
    y[tail >> 3] &= 0xc0;                            /* (TAIL is a multiple of 8) */
    uint64_t was = 0; memset(co[0] + nw, 0, 32); memset(co[1] + nw, 0, 32);
    for (int w = 0; w < nw; w++) { uint64_t v = in[w];
#define AGO(n) (v << n | was >> (64 - n))
        uint64_t c0 = v ^ AGO(2) ^ AGO(3) ^ AGO(6); co[0][w] = c0 ^ AGO(5); co[1][w] = c0 ^ AGO(1); was = v; }
#undef AGO
    static const float A4[4] = {-3, 3, -1, 1}; const float q2 = 1 / sqrtf(2), q16 = 1 / sqrtf(10); const uint16_t *src = SRC[mcs];
    for (int s = 0; s < ns; s++) {
        uint64_t b6[6]; const int at = s * nd, w = at >> 6, by = at & 63;
        for (int k = 0; k < 2; k++) for (int i = 0; i < 3; i++) b6[3 * k + i] = by ? co[k][w + i] >> by | co[k][w + i + 1] << (64 - by) : co[k][w + i];
#define BIT(j) (b6[src[j] >> 6] >> (src[j] & 63) & 1)
        memset(X, 0, sizeof X);
        if (bp == 2) for (int j = 0; j < 48; j++) X[BIN[j]] = (cf){ q2 * (2 * (int)BIT(2 * j) - 1), q2 * (2 * (int)BIT(2 * j + 1) - 1) };
        else for (int j = 0; j < 48; j++) X[BIN[j]] = (cf){ q16 * A4[BIT(4 * j) | BIT(4 * j + 1) << 1], q16 * A4[BIT(4 * j + 2) | BIT(4 * j + 3) << 1] };
#undef BIT
        o = symbol(o, X, s + 1); }
    for (int i = 0; i < total; i++) { o0[i].r *= rms; o0[i].i *= rms; }
    return total;
}
static inline int16_t s16(float v) { v = v > 32767 ? 32767 : v < -32767 ? -32767 : v; return (int16_t)lrintf(v); }
/* N taps (a multiple of 8, 2^14 is 1) times N samples */
#ifdef __SSE2__
#include <emmintrin.h>
static inline int16_t fir(const int16_t *h, const int16_t *x, int n)
{
    __m128i s = _mm_set1_epi32(0); for (int j = 0; j < n; j += 8) s = _mm_add_epi32(s, _mm_madd_epi16(_mm_loadu_si128((const __m128i *)(h + j)), _mm_loadu_si128((const __m128i *)(x + j))));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0x4e)); s = _mm_add_epi32(s, _mm_shuffle_epi32(s, 0xb1)); s = _mm_srai_epi32(_mm_add_epi32(s, _mm_set1_epi32(1 << 13)), 14); return (int16_t)_mm_cvtsi128_si32(_mm_packs_epi32(s, s));
}
#else
static inline int16_t fir(const int16_t *h, const int16_t *x, int n) { int32_t s = 1 << 13; for (int j = 0; j < n; j++) s += h[j] * x[j]; s >>= 14; return s > 32767 ? 32767 : s < -32768 ? -32768 : s; }
#endif
/* The whole way: PRE zeros, the frame, POST zeros, turned by CYC cycles a sample from the first zero on, then times UP / DOWN through H (NH taps, as scipy's upfirdn(H, x, UP, DOWN)).
 * H is scaled by 32767. In 16 bits, as a float for each of 11000 samples and 33 taps took a J4125 up to 1.3 ms a packet.
 * WORK: 2 * (PRE + frame + POST + 2 * (NH / UP + 1)) + NH + 2 * UP floats... see wtx_work(). Returns the samples written to OUT, or -1 (bad argument, too little room). */
int wtx_work(int n, int mcs, int pre, int post, int nh, int up) { int t = wtx_samples(n, mcs); if (t < 0 || pre < 0 || post < 0 || nh < 1 || up < 1) return -1; int L = ((nh + up - 1) / up + 7) & ~7; return 2 * t + 2 * (pre + t + post + 2 * L) + up * L; }
int wtx_frame(const uint8_t *pay, int n, int seq, int seed, int mcs, float rms, double cyc, int pre, int post, const float *h, int nh, int up, int down, float *work, int nwork, int16_t *out, int cap)
{
    int t = wtx_samples(n, mcs), need = wtx_work(n, mcs, pre, post, nh, up); if (need < 0 || nwork < need || down < 1) return -1;
    int L = ((nh + up - 1) / up + 7) & ~7, N = pre + t + post, W = N + 2 * L, no = (int)((((int64_t)(N - 1)) * up + nh + down - 1) / down); if (no > cap) return -1;
    cf *x = (cf *)work; int16_t *I = (int16_t *)(work + 2 * t), *Q = I + W, *P = Q + W; if (wtx_base(pay, n, seq, seed, mcs, rms * 32767, x) != t) return -1;
    memset(I, 0, 2 * W * sizeof *I); double a = 2 * M_PI * cyc, wr = cos(a), wi = sin(a), pr = cos(a * pre), pi = sin(a * pre);
    for (int i = 0; i < t; i++) { float r = (float)pr, q = (float)pi; I[L + pre + i] = s16(x[i].r * r - x[i].i * q); Q[L + pre + i] = s16(x[i].r * q + x[i].i * r); double z = pr * wr - pi * wi; pi = pr * wi + pi * wr; pr = z; }
    for (int p = 0; p < up; p++) for (int j = 0; j < L; j++) { int k = p + (L - 1 - j) * up; P[p * L + j] = k < nh ? s16(h[k] * (16384 / 32767.f)) : 0; }          /* taps of a phase, oldest input first */
    for (int p = 0; p < up; p++) { int s = 0; for (int j = 0; j < L; j++) s += P[p * L + j] < 0 ? -P[p * L + j] : P[p * L + j]; if (s >= 65535) return -1; }          /* it would not fit (far fewer samples out than in: not a rate for this) */
    for (int m = 0, k = 0, p = 0; m < no; m++) { out[2 * m] = fir(P + p * L, I + k + 1, L); out[2 * m + 1] = fir(P + p * L, Q + k + 1, L); for (p += down; p >= up; p -= up) k++; }          /* newest input K sits at I[L + K] */
    return no;
}
