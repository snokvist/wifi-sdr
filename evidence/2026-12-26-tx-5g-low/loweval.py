# mt-wifi-sdr evidence: the evaluation of low.txt; needs numpy. Fits only samples free of Wi-Fi bursts.   loweval.py sim: made-up signals
# loweval.py RECORDING JSON [MADE-UP]: carrier and image against the tone for each of lowsend.py's nine settings, and the correction that would fit
import os; os.environ['OPENBLAS_NUM_THREADS'] = '2'
import json, re, sys, numpy as np; H = os.path.dirname(os.path.abspath(__file__)) + '/../..'; sys.path[:0] = [H + '/tools']; import tx_null as N
src = open(H + '/evidence/2026-12-20-tx-2g/cal2g.py').read(); exec(re.search(r'^SEG, STEP.*?\n', src, re.M)[0].replace('SEG, STEP, GA = 1000000', 'SEG, STEP, GA = 0')); exec(re.search(r'^SETS = .*?\n', src, re.M)[0]); exec(src[src.index('def solve(M):'):src.index('def good(')])
FS = 20e6; db = N.db
def lines(z):
    """Powers of carrier, image, tone and an empty place, fitted block by block (3.3 ms) to the samples without foreign bursts"""
    n = 1 << 16; w = np.blackman(n); f = np.fft.fftfreq(n, 1 / FS); k = len(z) // n; Z = z[:k * n].reshape(k, n); p = np.median(abs(np.fft.fft(Z * w, axis=1)) ** 2, 0); m = abs(f - 6e6) < 150e3; ft = f[m][p[m].argmax()]
    out = []; kept = []; q = np.arange(n); E = np.exp(2j * np.pi * np.outer(np.array([ft - 1e6, ft - 2e6, ft, ft + 2.5e6]) / FS, q)).astype(np.complex64); h = n // 2; sm = lambda v, m: (lambda c: (c[m:] - c[:-m]))(np.cumsum(np.concatenate([np.zeros(m // 2 + 1), v, np.zeros(m - m // 2)])))[:n] / m
    fit = lambda x, ok: np.linalg.solve((Ek := E * ok).conj() @ E.T, Ek.conj() @ x)
    for x in Z[np.linspace(0, k - 1, min(k, 14)).astype(int)]:
        for _ in range(2): d = np.angle(np.vdot(E[2, :h], x[:h]).conj() * np.vdot(E[2, h:], x[h:])) / np.pi * FS / n; x = x * np.exp(-2j * np.pi * d / FS * q).astype(np.complex64)
        ok = np.ones(n, np.float32)
        for _ in range(3):
            s = sm(abs(x - fit(x, ok) @ E) ** 2, 128); ok = (sm((s > 2.5 * np.percentile(s[::16], 8)).astype(np.float32), 256) < 1e-3).astype(np.float32)
            if ok.mean() < .1: break
        if ok.mean() >= .1: out.append(abs(fit(x, ok)) ** 2); kept.append(ok.mean())
    if len(out) < 5: return (np.nan,) * 5
    v = np.median(out, 0); return float(v[0]), float(v[1]), float(v[2]), float(v[3]), ft - 6e6, float(np.mean(kept)), len(out)
def analyse(z, seg):
    """z: samples round the transmission; finds the tone, then the nine settings"""
    n = 2000; k = len(z) // n; e = np.exp(-2j * np.pi * 6e6 / FS * np.arange(n)); lev = np.empty(k)
    F = abs(np.fft.fft(z[:k * n].reshape(k, n) * np.hanning(n), axis=1)) ** 2; f = np.fft.fftfreq(n, 1 / FS); p = F[:, abs(f - 6e6) < 60e3].max(1); on = p > np.sqrt(np.percentile(p, 5) * np.percentile(p, 80)); i = np.flatnonzero(on); a = None
    w = int(9 * seg * FS / n); c = np.convolve(on, np.ones(w), 'valid'); a = int(c.argmax()) * n
    if c.max() < .9 * w: return None
    M = [lines(z[int(a + (q + .25) * seg * FS):int(a + (q + .8) * seg * FS)]) for q in range(9)]; cal, rms = solve([m[:3] for m in M]); return M, cal, rms
def show(name, r):
    if r is None: print(name, 'no whole tone found'); return
    M, c, rms = r; print(f'{name}: tone {db(M[0][2]):.1f} dBFS ({M[0][4] / 1e3:+.1f} kHz), carrier {db(M[0][0] / M[0][2]):.1f} dB, image {db(M[0][1] / M[0][2]):.1f} dB to it (floor {db(M[0][3] / M[0][2]):.1f}; free of bursts {100 * np.mean([m[5] for m in M]):.0f} %); would fit: I {c[0]:+.0f} Q {c[1]:+.0f} DAC steps, gain {c[2]:+.4f}, cross {c[3]:+.4f}; fits {rms[0]:.3f} {rms[1]:.3f}; all nine carrier', *(f'{db(m[0] / m[2]):.0f}' for m in M), 'image', *(f'{db(m[1] / m[2]):.0f}' for m in M))
def self_noise(z, rng, busy):
    """Wi-Fi-like bursts, 0.05 to 1.5 ms, 15 to 25 dB over the tone"""
    b = np.zeros(len(z), complex); k = 0
    while busy and k < len(z): n = int(rng.uniform(5e-5, 1.5e-3) * FS); m = min(n, len(z) - k); b[k:k + m] = .03 * 10 ** (rng.uniform(15, 25) / 20) * (rng.normal(size=m) + 1j * rng.normal(size=m)) / 2 ** .5; k += n + int(rng.exponential(n * (1 - busy) / busy)) + 300
    return b
if __name__ == '__main__' and sys.argv[1] == 'sim':
    rng = np.random.default_rng(1); R = 16e6 / 3; seg = .2; t = np.arange(int(seg * FS)) / FS
    for busy in [float(v) for v in sys.argv[2:]] or (0, .35):
     for li, lq, g, x in ((20, -35, .03, -.02), (-60, 10, -.05, .04)):          # the modulator's own faults, in DAC steps and parts
         z = [np.zeros(int(.3 * FS), complex)]
         for a, b, gg, xx in SETS: i = .3 * np.cos(2e6 * np.pi * t) + a / 512; q = (1 + gg) * .3 * np.sin(2e6 * np.pi * t) + xx * .3 * np.cos(2e6 * np.pi * t) + b / 512; z.append((i + li / 512) + 1j * ((1 + g) * q + x * i + lq / 512))
         z = np.concatenate(z + [np.zeros(int(.3 * FS), complex)]) * .1; z = z * np.exp(2j * np.pi * 5.02e6 / FS * np.arange(len(z))); z += self_noise(z, rng, busy); z += 1e-3 * (rng.normal(size=len(z)) + 1j * rng.normal(size=len(z))); show(f'made up, bursts {busy:.0%}: leak {li} {lq}, gain {g}, cross {x}', analyse(z.astype(np.complex64), seg))
elif __name__ == '__main__':
    r = N.Recording(sys.argv[1]); J = json.load(open(sys.argv[2])); i, j = np.searchsorted(r.t, [J['t0'] - 1, J['t1'] + 1]); show(f'{J["mhz"]} MHz', analyse(r.z(i, min(j, r.n - 1)).ravel(), J['seg']))
