# waybeam-sdr evidence/shaped-tx: the software receiver
# Receiver for 802.11a frames at any clock (64 samples a symbol at rate fs), numpy only: finds frames, SNR by decisions, bytes, FCS and the scrambler's start value. For checking recordings.
import os, sys, zlib, numpy as np; sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)) + '/../mt7921-soapy-tx']; import wifi_np as W
Lt = W.ofdm(W._L[None])[0]; US = np.array([k for k in range(-26, 27) if k]) ; RATES = {v[0]: (k, v) for k, v in W.MCS.items()}; RATES[(1, 1, 0, 1)] = ('bpsk12', ((1, 1, 0, 1), 1, 24, None)); PH = None
def viterbi(soft):
    """soft: n x 2, positive = 1, 0 = punctured -> bits"""
    n = len(soft); S = 64; ns = np.arange(S); m = np.full(S, -1e9); m[0] = 0; back = np.empty((n, S), np.uint8); out = np.empty((2, S, 2))        # state = last 6 bits, newest in bit 5
    for b in (0, 1):
        r = b << 6 | ns; r = np.stack([r >> (6 - d) & 1 for d in range(7)]); out[b, :, 0] = 2. * (r[list(W.TAP[0])].sum(0) & 1) - 1; out[b, :, 1] = 2. * (r[list(W.TAP[1])].sum(0) & 1) - 1
    for i in range(n):
        c0 = m + out[0] @ soft[i]; c1 = m + out[1] @ soft[i]; new = np.empty(S); a, b = c0[0::2], c0[1::2]; new[:32] = np.maximum(a, b); back[i, :32] = b > a; a, b = c1[0::2], c1[1::2]; new[32:] = np.maximum(a, b); back[i, 32:] = b > a; m = new
    s = int(np.argmax(m)); o = np.empty(n, np.uint8)
    for i in range(n - 1, -1, -1): o[i] = s >> 5; s = (s & 31) << 1 | back[i, s]
    return o
def demap(q, bpsc):
    if bpsc == 1: return q.real[..., None]
    f = lambda v: np.stack([v, 2 / np.sqrt(10) - abs(v)], -1); return np.stack([q.real, q.imag], -1) if bpsc == 2 else np.concatenate([f(q.real), f(q.imag)], -1)
def frames(z, thr=.55):
    """all frames in z; the carrier offset comes from the short training (up to +-1/32 of the clock)"""
    d = z[16:] * z[:-16].conj(); s = np.convolve(d, np.ones(96), 'valid'); e = np.convolve(abs(z) ** 2, np.ones(96), 'valid'); m = abs(s) / np.maximum(e[:len(s)], e[16:16 + len(s)]); m[e[:len(s)] < 2 * np.percentile(e, 10)] = 0; out = []; i = 0
    for p in np.flatnonzero(m > .8):
        if p < i: continue
        p += int(np.argmax(m[p:p + 60])); c = float(np.angle(s[p]) / 32 / np.pi); a = max(p - 100, 0); y = z[a:a + 60000]; o = one(y * np.exp(-2j * np.pi * c * np.arange(len(y))), thr)
        if o: f = o[0]; f['at'] += a; f['cfo'] += c; f['end'] += a; out.append(f); i = f['end']
        else: i = p + 200
    return out
def one(z, thr):
    """z: complex samples at the frame's own clock rate"""
    r = np.correlate(z, Lt, 'valid'); e = np.convolve(abs(z) ** 2, np.ones(64), 'valid'); c = abs(r) / np.sqrt(e * 64 + 1e-20); two = np.minimum(c[:-64], c[64:]); out = []; i = 0; P = np.flatnonzero(two > thr)
    for p in P:
        if p < i: continue
        p = p + int(np.argmax(two[p:p + 16])); L1, L2 = z[p:p + 64], z[p + 64:p + 128]; cfo = np.angle(np.vdot(L1, L2)) / 64; a = max(p - 4, 0); y = z[a:a + 80 * 700] * np.exp(-1j * cfo * np.arange(len(z[a:a + 80 * 700]))); F = lambda k: np.fft.fft(y[k:k + 64])[US % 64]
        H = (F(0) + F(64)) / 2 / W._L[US + 26]; N = np.mean(abs(F(0) - F(64)) ** 2) / 2; s = 128 + 16
        def sym(k): q = F(s + 80 * k) / H; pil = np.array([5, 19, 32, 46]); w = abs(H[pil]) ** 2; pv = q[pil] * np.array([1, 1, 1, -1]) * W.POL[k % 127]; g = np.sum(pv * w) / np.sum(w); return q * np.exp(-1j * np.angle(g))
        i = p + 400; D = np.array([j for j in range(52) if j not in (5, 19, 32, 46)]); pl = np.arange(48); inv = lambda b, bp: b[W.inter(np.arange(48 * bp), 48 * bp, bp)[0].argsort()]
        if len(y) < s + 160: break
        sig = viterbi(inv(demap(sym(0)[D] * abs(H[D]), 1).ravel(), 1).reshape(-1, 2)); 
        if sig[:18].sum() % 2 or tuple(sig[:4]) not in RATES: continue
        name, (_, bp, nd, keep) = RATES[tuple(sig[:4])]; n = int(sum(int(sig[5 + j]) << j for j in range(12))); K = -(-(16 + 8 * n + 6) // nd)
        if n < 14 or s + 80 * (K + 1) > len(y): continue
        Q = np.array([sym(k + 1) for k in range(K)])[:, D]; lv = {1: np.array([-1, 1.]), 2: np.array([-1, 1]) / np.sqrt(2), 4: np.array([-3, -1, 1, 3]) / np.sqrt(10)}[bp]; near = lambda v: lv[np.argmin(abs(v[..., None] - lv), -1)]; X = near(Q.real) + (1j * near(Q.imag) if bp > 1 else 0); h2 = abs(H[D]) ** 2; snr = 10 * np.log10(np.sum(h2 * abs(X) ** 2) / np.sum(h2 * abs(Q - X) ** 2))
        so = np.concatenate([inv(demap(q * 1, bp).reshape(48, bp).ravel() * np.repeat(abs(H[D]), bp), bp) for q in Q])
        if keep: t = np.zeros((len(so) // 4, 6)); t[:, list(keep)] = so.reshape(-1, 4); so = t.ravel()
        b = viterbi(so.reshape(-1, 2)); sd = [x for x in range(1, 128) if np.array_equal(W.lfsr(x, 16), b[:16])]; by = b''; ok = False
        if sd: d = b ^ W.lfsr(sd[0], len(b)); by = np.packbits(d[16:16 + 8 * n], bitorder='little').tobytes(); ok = zlib.crc32(by[:-4]).to_bytes(4, 'little') == by[-4:]
        out.append(dict(at=p, rate=name, len=n, snr=float(snr), seed=sd[0] if sd else None, ok=ok, cfo=float(cfo / 2 / np.pi), bytes=by, h=h2, end=p + s + 80 * (K + 1) - 40)); return out; i = p + s + 80 * (K + 1) - 40
    return out
if __name__ == '__main__':
    rng = np.random.default_rng(2)
    for m, snr in (('qpsk12', 12), ('qam34', 25), ('qpsk12', 25)):
        x = np.concatenate([np.r_[np.zeros(900), W.frame(rng.bytes(100), k, 1 + 9 * k, mcs=m, rms=1.)] for k in range(8)] + [np.zeros(500)]); x = np.convolve(x, [1, .3j, .1]) * np.exp(2j * np.pi * float(sys.argv[1] if len(sys.argv) > 1 else .003) * np.arange(len(x) + 2)); x += 10 ** (-snr / 20) * (rng.normal(size=len(x)) + 1j * rng.normal(size=len(x))) / np.sqrt(2)
        o = frames(x); print(m, snr, 'dB made up:', len(o), 'of 8 found,', sum(f['ok'] for f in o), 'right, SNR', round(float(np.median([f['snr'] for f in o])), 1), 'seeds', [f['seed'] for f in o], 'sent', [1 + 9 * k for k in range(8)])
