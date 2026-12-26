# lateval.py DIR...: per kind of packet the time from the interface to its last sample at the DAC (less the pause behind it), both ends; their sum is a ping but for the receivers
import json, sys, numpy as np, os
def end(p, rate, post=450 / 5e6):
    N = json.load(open(p + '.json')); W = np.fromfile(p + '.when', '<u8').reshape(-1, 2); W = W[W[:, 1] > 0]; starts = np.r_[np.flatnonzero(W[:, 0] == 0), len(W)]; R = []
    for k, cum, t, n, h in N:
        if t is None or k >= len(starts) - 1: continue
        w = W[starts[k] + 1:starts[k + 1]]; i = np.searchsorted(w[:, 0], cum)
        if i < len(w): R.append((t, n, w[i, 1] / 1e9 - (int(w[i, 0]) - cum) / rate - post - t))
    return np.array(R)
for d in sys.argv[1:]:
    ph = json.load(open(d + '/phases.json')); A, B = end(d + '/lat-a', 7.5e6), end(d + '/lat-b', 16e6 / 3); S = json.load(open(d + '/clock.json'))
    print(os.path.basename(d))
    for name, t0, t1, n in ph:          # wall clock; each end's raw clock against it
        r = []
        for X, off in ((A, S['a']), (B, S['b'])):
            t = X[:, 0] + off; m = (t >= t0) & (t <= t1 + .2) & (X[:, 1] == n if n > 0 else X[:, 1] > 1000); r.append(X[m, 2] * 1e3)
        if min(map(len, r)) < 5: print('  ', name, 'too few', [len(x) for x in r]); continue
        s = np.add.outer(np.random.default_rng(1).choice(r[0], 400), np.random.default_rng(2).choice(r[1], 400)).ravel()
        print(f"   {name:26} MT7922 {np.median(r[0]):5.2f}  MT7921 {np.median(r[1]):5.2f}  sum: mean {s.mean():5.2f} median {np.median(s):5.2f} 99 % {np.percentile(s, 99):5.2f} ms  ({len(r[0])}/{len(r[1])})")
