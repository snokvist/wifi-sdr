# waybeam-sdr evidence/shaped-tx: what arrived in 5 MHz mode. evnative.py DIR (a wsdr_rxtest --rec-format u64 recording z) OFFSET_HZ
import os, sys, json, struct, random, numpy as np; sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)) + '/../../mediatek/tools', os.path.dirname(os.path.abspath(__file__))]; import tx_null as N, rx11a as X
from scipy.signal import resample_poly
r = N.Recording(sys.argv[1] + '/z'); off = float(sys.argv[2]); print('recording', round(r.n * N.NB / N.FS, 1), 's'); B = 2000; got = []; lev = []
for i in range(0, r.n - 1, B):
    z = r.z(i, min(i + B + 40, r.n - 1)).ravel(); z = z * np.exp(-2j * np.pi * off / N.FS * np.arange(len(z))); z = resample_poly(z, 1, 4, window=('kaiser', 7.)); lev.append(np.median(abs(z) ** 2))
    if np.percentile(np.convolve(abs(z) ** 2, np.ones(200) / 200, 'same')[::50], 99) < 3 * lev[-1]: continue
    for f in X.frames(z): got.append((i * N.NB / N.FS + f['at'] / 5e6, f))
seen = {}
for t, f in got: seen[round(t, 3)] = (t, f)
got = [seen[k] for k in sorted(seen)]; ok = [(t, f) for t, f in got if f['ok']]; print(len(got), 'frames,', len(ok), 'with a right FCS')
ours = [(t, f, struct.unpack('<I', f['bytes'][24:28])[0]) for t, f in ok if f['len'] == 128]; good = {k for t, f, k in ours if k < 200 and f['bytes'][28:124] == random.Random(k).randbytes(96)}; print('of our 200:', len(good), 'complete and right')
if ours:
    s = np.array([f['snr'] for _, f, _ in ours]); c = np.array([f['cfo'] for _, f, _ in ours]) * 5e3; print('SNR median %.1f, 5 %% %.1f, 95 %% %.1f dB; carrier %+.1f kHz; rates %s; seeds %s' % (*np.percentile(s, [50, 5, 95]), np.median(c), {f['rate'] for _, f, _ in ours}, sorted({f['seed'] for _, f, _ in ours}))); print('from %.2f to %.2f s, header' % (ours[0][0], ours[-1][0]), ours[0][1]['bytes'][:24].hex(), ours[-1][1]['bytes'][:24].hex())
    h = np.median([f['h'] / f['h'].mean() for _, f, _ in ours], 0); print('channel, dB over the 52 carriers:', *np.round(10 * np.log10(h[::4]), 1))
from collections import Counter; print('others:', Counter((f['rate'], f['len'], f['seed']) for t, f in got if f['len'] != 128).most_common(6))
