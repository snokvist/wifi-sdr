# slowlink_eval.py RECORDING OUTDIR: SNR of each packet against its known samples, 5 and 2.5 MHz wide
import json, os, sys, numpy as np; H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [H, os.path.expanduser('~/.cache/mt-tx/mt7921air/tools')]; import mix7, tx_null as N; from scipy.signal import resample_poly
r = N.Recording(sys.argv[1]); O = sys.argv[2]; db = lambda x: 10 * np.log10(max(x, 1e-15)); FS = 20e6; NB = N.NB; print(f'{r.n * NB / FS:.1f} s recorded')
def power():
    """of each 0.1 ms: 1 MHz beside the carrier on both sides"""
    n = 2048; w = np.hanning(n).astype(np.float32); f = np.fft.fftfreq(n, 1 / FS) - 5e6; m = (abs(f) < 1.1e6) & (abs(f) > .15e6); p = []
    for i in range(0, r.n, 64): z = r.z(i, min(i + 64, r.n)).ravel().reshape(-1, n); p.append((abs(np.fft.fft(z * w, axis=1)) ** 2)[:, m].sum(1) / n / (w ** 2).sum())
    return np.concatenate(p), n / FS
p, dt = power(); lo = np.percentile(p, 20); on = p > np.sqrt(lo * np.percentile(p, 99.5)); e = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0])); b = [(a, c) for a, c in zip(e[::2], e[1::2])]; B = []
for a, c in b:
    if B and a - B[-1][1] <= 2: B[-1][1] = c
    else: B.append([a, c])
B = [x for x in B if x[1] - x[0] >= 4]; res = []; X = {}
def grid(x, DIV_, n_sym): return np.fft.fft(x[:n_sym * 80].reshape(-1, 80)[:, 16 - 4:80 - 4], axis=1)          # (4 samples early: inside the guard interval)
def one(z, k, div):
    if k not in X: X[k] = mix7.make(0, k, 0.).astype(np.complex64)
    x = X[k]; y = resample_poly(z * np.exp(-2j * np.pi * 5e6 / FS * np.arange(len(z))), 1, 4 * div).astype(np.complex64); m = 1 << int(np.ceil(np.log2(len(x) + len(y)))); best = (0, 0, 0)
    for khz in np.arange(-88, 89, 4) / div:          # the crystals' rest, coarse, by the preamble
        q = x[250:570] * np.exp(2j * np.pi * khz * 1e3 / (5e6 / div) * np.arange(320)); c = abs(np.fft.ifft(np.fft.fft(y, m) * np.conj(np.fft.fft(q, m))))[:len(y)]; i = int(c.argmax())
        if c[i] > best[0]: best = (c[i], i, khz)
    _, at, khz = best; f = x[250:len(x) - 250]
    if at + len(f) > len(y): return None
    y = y[at:at + len(f)] * np.exp(-2j * np.pi * khz * 1e3 / (5e6 / div) * np.arange(len(f))); g = y * np.conj(f); h = 64; s = g[:len(g) // h * h].reshape(-1, h).sum(1)
    for _ in range(2): d = np.angle((s[1:] * np.conj(s[:-1])).sum()) / h; y = y * np.exp(-1j * d * np.arange(len(y))); g = y * np.conj(f); s = g[:len(g) // h * h].reshape(-1, h).sum(1)
    rho = abs(np.vdot(f, y)) / np.sqrt((abs(f) ** 2).sum() * (abs(y) ** 2).sum()); ns = (len(f) - 320) // 80; F, Y = grid(f[320:], div, ns), grid(y[320:], div, ns); car = np.r_[1:27, 38:64]; F, Y = F[:, car], Y[:, car]; c = np.where(car > 32, car - 64, car)
    for _ in range(3):          # one phase and one slope a symbol (clocks), one channel for the packet
        Hh = (Y * np.conj(F)).sum(0) / (abs(F) ** 2).sum(0); R = Y * np.conj(F * Hh); a = np.angle(R.sum(1)); R = R * np.exp(-1j * a[:, None]); sl = (c * R.imag).sum(1) / (c ** 2 * R.real).sum(1); Y = Y * np.exp(-1j * (a[:, None] + sl[:, None] * c))
    E = Y - F * Hh; dof = ns * 52 / max(1, ns * 52 - 52 - ns); return rho, db((abs(F * Hh) ** 2).sum() / (abs(E) ** 2).sum() / dof), khz
J = json.load(open(O + '/many.json')) if os.path.exists(O + '/many.json') else []; T = r.t[0] + np.array([x[0] for x in B]) * dt; print(len(B), 'bursts in all; starts:', [(x['div'], round(x['t0'] - r.t[0], 2), round(x['t1'] - r.t[0], 2)) for x in J])
for s in J:          # the packets of a start leave every 10 ms (20 at half speed): burst by burst onto that grid, the best fit counts
    div = s['div']; n = 80 // div; sp = .01 * div; w = np.flatnonzero((T > s['t0'] - .3) & (T < s['t1'] + .3)); hit = []
    for a in w[:60]: k = np.rint((T[w] - T[a]) / sp); ok = (abs(T[w] - T[a] - k * sp) < .0015) & (k >= 0) & (k < n); hit.append((len(set(k[ok])), a))
    if not hit: print('nothing in a start'); continue
    m, a0 = max(hit, key=lambda x: (x[0], -x[1])); got = 0; seen = set()
    for q in w:
        k = int(np.rint((T[q] - T[a0]) / sp))
        if k in seen or not 0 <= k < n or abs(T[q] - T[a0] - k * sp) > .0015: continue
        i = max(0, int(B[q][0] * dt * FS) - 3000); L_ = int((len(mix7.make(0, k, 0.)) + 400) * 4 * div) + 3000; z = r.z(i // NB, (i + L_) // NB + 1).ravel()[i % NB:][:L_]; o = one(z, k, div)
        if o and o[0] > .5: seen.add(k); got += 1; res.append(dict(div=div, kind=mix7.KIND[k % 9][0], n=mix7.KIND[k % 9][1], rho=float(o[0]), snr=float(o[1]), khz=float(o[2]), level=float(db(np.median(p[B[q][0] + 1:max(B[q][0] + 2, B[q][1] - 1)])))))
    print(f'start at {5 / div} MHz: {len(w)} bursts, {got} of {n} packets found')
idle = float(db(lo)); json.dump(dict(res=res, idle=idle), open(O + '/slowlink.json', 'w'))
for div in (1, 2):
    v = [x for x in res if x['div'] == div]
    if v: s = np.array([x['snr'] for x in v]); print(f'{5 / div} MHz wide: {len(v)} packets, SNR median {np.median(s):.1f}, 5 % {np.percentile(s, 5):.1f}, 95 % {np.percentile(s, 95):.1f} dB; like the known packet {np.median([x["rho"] for x in v]):.3f}; level near the carrier {np.median([x["level"] for x in v]):.1f}, pauses {idle:.1f} dBFS |', ' '.join(f'{m}/{n} {np.median([x["snr"] for x in v if (x["kind"], x["n"]) == (m, n)]):.1f}' for m, n in dict.fromkeys(mix7.KIND)))
