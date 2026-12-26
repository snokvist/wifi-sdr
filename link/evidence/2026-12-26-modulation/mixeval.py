# mixeval.py FILE.pkt: loss of the two modulations that took turns by packet number
import sys, collections, bisect
R = []
for l in open(sys.argv[2]) if len(sys.argv) > 2 else ():
    if l.startswith('ROUND'): R.append([float(l.split()[2]), 0., l.split()[1]])
    elif l.startswith('END'): R[-1][1] = float(l.split()[1])
phase = lambda t: next((k for a, b, k in R if a + .5 < t < b - .3), 'between'); PH = collections.defaultdict(lambda: [0, 0, 0, 0])
P = [l.split() for l in open(sys.argv[1])]; G = [(float(t), int(n), int(k) & 127, int(r), int(l), int(e)) for t, n, k, r, d, l, e in P if d == '0']; print(len(P), 'packets noted,', len(G), 'right')
got, lost, rates = collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter); at = []; last = None; pairs = collections.Counter(); lev = collections.defaultdict(lambda: [0, 0, 0, 0])
for t, n, k, r, l, e in G:
    if last is not None and 0 < (d := (n - last) & 0xffff) < 5000:
        miss = [(last + i) & 0xffff for i in range(1, d)]
        for m in miss: lost[m & 1] += 1; at.append((t, m & 1)); lev[l][2 + (m & 1)] += 1; PH[phase(t)][2 + (m & 1)] += 1
        if len(miss) > 1: pairs[len(miss)] += 1
    last = n
    if k == 0: got[n & 1] += 1; rates[n & 1][r] += 1; lev[l][n & 1] += 1; PH[phase(t)][n & 1] += 1
for p, name in ((0, '16-QAM 3/4'), (1, '16-QAM 1/2')): a = lost[p] + got[p]; print(f'{name}: {lost[p]} of {a} lost = {100 * lost[p] / max(a, 1):.3f} %; rates the chip reported {dict(rates[p])}')
for k, v in PH.items(): print(f'{k}: 3/4 {v[2]} of {v[0] + v[2]} lost = {100 * v[2] / max(1, v[0] + v[2]):.3f} %, 1/2 {v[3]} of {v[1] + v[3]} = {100 * v[3] / max(1, v[1] + v[3]):.3f} %')
print('several lost in a row (how many: how often):', dict(pairs)); t0 = G[0][0] if G else 0
print('by level of the packet after it: level, 3/4 lost %, 1/2 lost %'); [print(f'  {l}: {100 * v[2] / max(1, v[0] + v[2]):6.2f} {100 * v[3] / max(1, v[1] + v[3]):6.2f}   ({v[0] + v[2]}, {v[1] + v[3]} packets)') for l, v in sorted(lev.items()) if v[0] + v[1] > 100]
b = collections.Counter((int(t - t0) // 10, p) for t, p in at); print('each 10 s, lost 3/4 and 1/2:', [(b[i, 0], b[i, 1]) for i in range(max((i for i, _ in b), default=-1) + 1)])
