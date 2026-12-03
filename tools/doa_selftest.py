#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# doa_selftest.py — the DoA math against synthetic plane waves (no hardware): the sign conventions of
# bu_doa.py (u = sin(theta), positive toward antenna B), the skew and calibration removal, and
# doa_bearing.py's fusion over an L of two adapters (unique azimuth) and over one adapter (the
# front/back mirror pair, flagged ambiguous); with build/wsdr_probe, the pk48 recording format round trip
# (packed by the C++ writer's code, read back by wsdr_rec.py's decoders). Exits non-zero on a failure.
import json, math, os, subprocess, sys, tempfile
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bu_doa as D
import doa_bearing as F

rng = np.random.default_rng(1)
CENTRE = 5190e6
F_BB = -10e6 + D.USED * 312.5e3
fails = []


def check(name, ok, detail):
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}")
    if not ok:
        fails.append(name)


def measured_r(pa, pb, s, tau=0.0, phi=0.0, snr_db=25.0):
    """A conj B per bin for a plane wave from unit direction s: the received phase at position p is
    +2 pi f (p . s) / c (the antenna nearer the source sees the wave first); plus a hardware skew tau
    (B leads A) and a fixed A/B phase phi, plus noise."""
    f = CENTRE + F_BB
    ha = np.exp(2j * np.pi * f * (pa @ s) / D.C)
    hb = np.exp(2j * np.pi * f * (pb @ s) / D.C) * np.exp(2j * np.pi * F_BB * tau) * np.exp(-1j * phi)
    n = 10 ** (-snr_db / 20) / math.sqrt(2)
    ha = ha + n * (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f)))
    hb = hb + n * (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f)))
    return ha * np.conj(hb)


# 1. one adapter: theta from broadside, positive toward B
d = 0.028
pa, pb = np.zeros(3), np.array([0.0, d, 0.0])  # baseline along +y
w = np.ones(len(F_BB))
errs = []
for th in range(-80, 81, 10):
    # source at angle th from broadside (+x), rotated toward +y (toward B)
    s = np.array([math.cos(math.radians(th)), math.sin(math.radians(th)), 0.0])
    R = measured_r(pa, pb, s)
    u, cands, q, _ = D.solve_u(R, w, CENTRE + F_BB, d)
    errs.append(math.degrees(math.asin(u)) - th)
check("single adapter, theta toward B is positive", max(map(abs, errs)) < 1.0, f"max error {max(map(abs, errs)):.2f} deg")

# 2. skew and calibration removal: tau = 143 ns, phi = 92 deg, then the compensation bu_doa applies
s = np.array([math.cos(math.radians(30)), math.sin(math.radians(30)), 0.0])
R = measured_r(pa, pb, s, tau=143e-9, phi=math.radians(92))
entry = {"bins_hz": F_BB.tolist(), "phase_deg": [92.0] * len(F_BB)}  # the offset R carries
Rc = R * np.exp(2j * np.pi * F_BB * 143e-9) * np.exp(-1j * D.cal_phase(entry, F_BB))
u, _, q, _ = D.solve_u(Rc, w, CENTRE + F_BB, d)
check("skew + phase calibration removed", abs(math.degrees(math.asin(u)) - 30) < 1.0 and q > 0.9,
      f"theta {math.degrees(math.asin(u)):.2f} (want 30), quality {q:.3f}")

# 3. fusion: an L of two adapters, every 30 deg. d = 2.3 cm = 0.4 lambda: at d = lambda/2 the two
# endfire directions of a baseline give the same phase (+-pi), so an L cannot tell 0 from 180 deg
d = 0.023
geom = {"station": {"id": "t", "heading_deg": 0.0}, "adapter": [
    {"mac": "aa", "ant_a": [0, 0, 0], "ant_b": [0, d, 0]},
    {"mac": "bb", "ant_a": [0.05, 0, 0], "ant_b": [0.05 + d, 0, 0]}]}
bases = F.baselines(geom)
worst, amb = 0.0, 0
for az in range(0, 360, 30):
    s = np.array([math.cos(math.radians(az)), math.sin(math.radians(az)), 0.0])
    recs = {}
    for ad in geom["adapter"]:
        R = measured_r(np.array(ad["ant_a"], float), np.array(ad["ant_b"], float), s)
        recs[ad["mac"]] = {"centre_hz": CENTRE, "r": [[fb, z.real, z.imag, 1.0] for fb, z in zip(F_BB, R)]}
    res = F.solve(recs, bases)
    err = abs((res["azimuth_deg"] - az + 180) % 360 - 180)
    worst = max(worst, err)
    amb += res["ambiguous"]
check("L of two adapters, 12 azimuths", worst < 1.0 and amb == 0, f"worst error {worst:.2f} deg, ambiguous {amb}")

# 4. one adapter alone: the mirror pair (theta and 180 - theta about its baseline axis)
s = np.array([math.cos(math.radians(40)), math.sin(math.radians(40)), 0.0])
R = measured_r(np.zeros(3), np.array([0, d, 0.0]), s)  # adapter "aa" as in the geometry
res = F.solve({"aa": {"centre_hz": CENTRE, "r": [[fb, z.real, z.imag, 1.0] for fb, z in zip(F_BB, R)]}}, bases)
c = sorted(res["candidates_deg"])
check("one adapter: front/back ambiguity flagged", res["ambiguous"] and len(c) == 2 and
      min(abs(c[0] - 40), abs(c[1] - 40)) < 1 and min(abs(c[0] - 140), abs(c[1] - 140)) < 1,
      f"candidates {res['candidates_deg']} (want 40 and 140)")

# 5. spacing above lambda/2: several u candidates
d2 = 0.06
R = measured_r(np.zeros(3), np.array([0, d2, 0.0]), np.array([1.0, 0, 0]))
u, cands, q, _ = D.solve_u(R, w, CENTRE + F_BB, d2)
check("d > lambda/2 lists every candidate", len(cands) >= 2 and min(abs(x) for x in cands) < 0.02,
      f"d = {d2*100:.0f} cm, candidates u {cands}")

# 6. pk48 (src/pk48.h) is lossless: noise, full-scale, all-zero blocks and a bank with bits [63:48] set
probe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "wsdr_probe")
if os.path.exists(probe):
    import wsdr_rec as R
    NS = 8192
    f = rng.normal(0, 20, (6, NS, 4)).round().clip(-2048, 2047).astype(np.int64)
    f[1, :100] = rng.choice([-2048, 2047], (100, 4))  # the 12-bit extremes
    f[2, 32:96] = 0                                    # blocks of width 0
    w = np.zeros((6, NS), np.uint64)
    for k in range(4):
        w |= (f[..., k] & 0xFFF).astype(np.uint64) << np.uint64(12 * k)
    w[3, 7] |= np.uint64(1) << np.uint64(60)           # stored raw
    with tempfile.TemporaryDirectory() as d:
        w.astype("<u8").tofile(os.path.join(d, "t.u64"))
        out = subprocess.run([probe, "pack", os.path.join(d, "t.u64"), os.path.join(d, "t.pk48")],
                             capture_output=True, text=True).stdout
        with open(os.path.join(d, "t.json"), "w") as fp:
            json.dump({"format": "pk48", "sample_rate": 40e6, "dma": 4, "bank_samples": NS,
                       "files": {"iq": "t.pk48"}}, fp)
        rec, ok = R.Recording(os.path.join(d, "t")), []
        for lib in (R._PK48_LIB, None):  # the C++ decoder, then numpy's
            R._PK48_LIB = lib
            ok.append(np.array_equal(rec._pk.words(0, rec.n), w.reshape(-1)) and
                      np.array_equal(rec._pk.words(NS - 3, 70), w.reshape(-1)[NS - 3:NS + 67]))
    check("pk48 round trip (C++ and numpy decoders)", rec.n == 6 * NS and all(ok) and rec._pk.raw.tolist() == [0, 0, 0, 1, 0, 0],
          f"{json.loads(out)['ratio']:.2f}x, decoders {ok}, raw banks {rec._pk.raw.nonzero()[0].tolist()}")
else:
    print("skip pk48 round trip: no build/wsdr_probe")

sys.exit(1 if fails else 0)
