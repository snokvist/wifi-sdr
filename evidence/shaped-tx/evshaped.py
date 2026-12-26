# waybeam-sdr evidence/shaped-tx: what arrived of the hidden packets. evshaped.py DIR (a wsdr_rxtest --rec-format u64 recording z)
import os, sys, struct, random, numpy as np; os.environ['OPENBLAS_NUM_THREADS'] = '4'; sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)) + '/../../mediatek/tools', os.path.dirname(os.path.abspath(__file__))]; import tx_null as N, rx11a as X
from scipy.signal import resample_poly
N.FS = 40e6; r = N.Recording(sys.argv[1] + '/z'); off = -11.5e6; B = 1000; got = {}; n = 512; f = np.fft.fftshift(np.fft.fftfreq(n, 1 / 40)); spec = []; on_t = []
for i in range(0, r.n - 1, B):
    z = r.z(i, min(i + B + 40, r.n - 1)).ravel(); P = abs(np.fft.fft(z[:len(z) // n * n].reshape(-1, n) * np.hanning(n), axis=1)) ** 2; tot = P.sum(1); q = tot > 8 * np.percentile(tot, 20)
    if q.mean() < .005: continue
    spec.append(np.fft.fftshift(P[q].mean(0) - P[~q].mean(0))); on_t.append((i * N.NB / 40e6, q.mean(), 10 * np.log10(tot[q].mean() / np.median(tot))))
    y = resample_poly(z * np.exp(-2j * np.pi * off / 40e6 * np.arange(len(z))), 1, 8, window=('kaiser', 7.))
    for g in X.frames(y): got[round(i * N.NB / 40e6 + g['at'] / 5e6, 3)] = g
print(f'{r.n * N.NB / 40e6:.1f} s; bursts:', *(f'{t:.2f}s {100 * q:.1f}% {d:.0f}dB' for t, q, d in on_t[:14]))
if spec: s = np.mean(spec, 0); s = 10 * np.log10(np.maximum(s, s.max() * 1e-5) / s.max()); print('spectrum every 2 MHz from -20:', *np.round([s[abs(f - k) < 1].mean() for k in range(-20, 21, 2)], 1))
g = list(got.values()); ok = [x for x in g if x['ok']]; num = {struct.unpack('<I', x['bytes'][24:28])[0] for x in ok if x['bytes'][28:124] == random.Random(struct.unpack('<I', x['bytes'][24:28])[0]).randbytes(96)}; print(len(g), 'hidden packets found,', len(ok), 'with a right FCS; of our 200', len(num), 'complete and right')
if g: v = np.array([x['snr'] for x in g if x['len'] == 128]); print('SNR median %.1f, 5 %% %.1f, 95 %% %.1f dB; carrier %+.1f kHz; seeds seen %d different' % (*np.percentile(v, [50, 5, 95]), 5e3 * np.median([x['cfo'] for x in g]), len({x['seed'] for x in ok})))
