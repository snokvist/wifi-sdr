#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# bu_doa.py — per-packet angle of arrival from one 8812BU's two coherent paths (a 2-element
# interferometer), offline, from a wsdr_probe stream recording at 40 MS/s (--dma 4 --path ab, cs16
# or --raw).
#
#   tools/bu_doa.py PREFIX [--geometry station.toml] [--cal cal.json] [--seconds S] [--bursts]
#                   [--out FILE.jsonl]
#
# Wi-Fi frames (kind "ltf"): per 20 MHz half of the 40 MHz capture, frames are found by their L-LTF on
# A and B together; per frame the channel estimates H_A, H_B on the 52 subcarriers give
# R_k = H_A conj(H_B). The A/B skew (B leads A by tau, ~146 ns, FINDINGS "8822B dual-path tap") is a
# timing offset of the sampled stream, so it is a phase slope over the BASEBAND frequency of each bin:
# R_k * exp(+j 2 pi f_bb,k tau). The calibration then removes the remaining per-bin offset
# phi_cal(f_bb) (tools/bu_cal.py). What is left is the geometry: for a plane wave from unit direction
# s, and baseline vector b = p_B - p_A of length d, arg R_k = -2 pi f_rf,k d u / c with u = b.s/d =
# sin(theta), theta from broadside, positive toward antenna B. Each bin uses its own RF frequency (its
# own lambda), bins are weighted by w_k = SA SB / (1 + SA + SB) (SA, SB: per-bin SNR on each path, from
# the two LTF symbols), and u is found by a grid search of Re(sum_k w_k R_k exp(+j 2 pi f_rf,k d u / c))
# over [-1, 1] (a closed-form arcsin of one phase would hide the ambiguity: with d > lambda/2 several u
# fit, and all are reported).
#
# Non-Wi-Fi bursts (kind "burst", --bursts): an energy detector on |A|^2 + |B|^2, then the A/B
# cross-spectrum over the burst (Welch, 64 bins at 40 MS/s, skew-compensated), restricted to the bins
# that stand above the noise, and the same search.
#
# One JSON line per frame/burst: time (sample, chip us, host monotonic ns, wall ns), station, adapter
# (efuse MAC), centre, the half, u and theta (all candidates when ambiguous), SNR, quality (|coherent
# sum| / sum of magnitudes at the peak: 1 = one plane wave explains every bin), CFO and level.
# Without a calibration the angles are relative (uncalibrated: true), useful for stability only.
import argparse, json, math, os, sys
import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter1d

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wsdr_rec import Recording

C = 299792458.0
TAU_DEFAULT = -1.5e-9  # B leads A by this with both paths' RX IQK applied (measured, one unit; 143 ns when
                       # path B's failed: FINDINGS "A/B calibration across bring-ups")

LTF = [1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 0,
       1, -1, -1, 1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, 1, 1, -1, -1, 1, -1, 1, -1, 1, 1, 1, 1]
KS = np.arange(-26, 27)
USED = KS[KS != 0]
LVAL = np.array(LTF, float)[KS != 0]
LREF = np.fft.ifft(np.array([dict(zip(KS, LTF)).get(k if k < 32 else k - 64, 0) for k in range(64)], complex))


def load_toml(path):
    import tomllib
    with open(path, "rb") as f:
        return tomllib.load(f)


def adapter_geometry(geom, mac):
    """(d, unit baseline vector A->B in the station frame, label) for this adapter, or None."""
    if not geom:
        return None
    for a in geom.get("adapter", []):
        if a.get("mac", "").lower() == mac.lower():
            pa, pb = np.array(a["ant_a"], float), np.array(a["ant_b"], float)
            v = pb - pa
            return float(np.linalg.norm(v)), v / np.linalg.norm(v), a.get("label", mac)
    return None


def cal_entry(cal, mac, centre_hz, fs, b_applied=None):
    """The calibration entry for this unit nearest the centre at this rate, preferring one made in the
    same path-B RX IQK state (it moves the A/B delay by ~145 ns)."""
    if not cal:
        return None
    ents = [e for e in cal.get("units", {}).get(mac.lower(), {}).get("entries", []) if e.get("fs") == fs]
    same = [e for e in ents if e.get("rx_iqk_b_applied") == b_applied]
    ents = same or ents
    if not ents:
        return None
    return min(ents, key=lambda e: abs(e["centre_hz"] - centre_hz))


def cal_phase(entry, f_bb):
    """phi_cal at baseband frequencies f_bb (rad): phi0 + the per-bin residual table (interpolated
    on the unit circle)."""
    if entry is None:
        return np.zeros_like(f_bb)
    bins = np.array(entry.get("bins_hz", []), float)
    if len(bins):
        z = np.exp(1j * np.radians(np.array(entry["phase_deg"], float)))
        zi = np.interp(f_bb, bins, z.real) + 1j * np.interp(f_bb, bins, z.imag)
        return np.angle(zi)
    return np.full_like(f_bb, math.radians(entry.get("phi0_deg", 0.0)))


_MIX = {}
_FIR = signal.firwin(129, 9.5e6, fs=40e6).astype(np.float32)


def to_half(x, off, fs=40e6):
    """Shift the 20 MHz half centred at `off` Hz to 0, low-pass (+-9.5 MHz) and decimate to 20 MS/s."""
    key = (len(x), off, fs)
    if key not in _MIX:  # the same mixer for every chunk (its phase cancels in A conj B)
        if len(_MIX) > 4:
            _MIX.clear()
        _MIX[key] = np.exp(-2j * np.pi * off / fs * np.arange(len(x))).astype(np.complex64)
    y = (x - x.mean()) * _MIX[key]
    return signal.oaconvolve(y, _FIR, mode="same")[::2]


def ltf_detect(ya, yb, thr=0.6):
    """Indices (20 MS/s) where an L-LTF starts on A and B together: the joint normalised correlation
    with one 64-sample LTF symbol peaks >= thr and again one symbol later."""
    r = LREF
    nr = np.linalg.norm(r)
    ca = signal.oaconvolve(ya, np.conj(r[::-1]), mode="valid")
    cb = signal.oaconvolve(yb, np.conj(r[::-1]), mode="valid")
    ea = np.convolve(np.abs(ya) ** 2, np.ones(64), mode="valid")
    eb = np.convolve(np.abs(yb) ** 2, np.ones(64), mode="valid")
    c = np.sqrt((np.abs(ca) ** 2 + np.abs(cb) ** 2) / ((ea + eb) * nr ** 2 + 1e-9))
    pk = (c >= thr) & (c == maximum_filter1d(c, 33))
    cand = np.flatnonzero(pk)
    cand = cand[cand + 64 + 2 < len(c)]
    out, last = [], -10 ** 9
    for i in cand:
        if i < last + 128:
            continue
        j = i + 62 + int(np.argmax(c[i + 62:i + 67]))
        if c[j] >= thr and abs(j - i - 64) <= 1:
            out.append(i)
            last = i
    return np.array(out, int)


def frame_r(ya, yb, i):
    """R_k, per-bin SNR on A and B, CFO (Hz) and level (dB) of the L-LTF at i (20 MS/s)."""
    def est(y):
        Y1 = np.fft.fft(y[i:i + 64])[USED % 64]
        Y2 = np.fft.fft(y[i + 64:i + 128])[USED % 64]
        return Y1, Y2
    A1, A2 = est(ya)
    B1, B2 = est(yb)
    # CFO from the advance between the symbols (both paths): rotate symbol 2 back before averaging
    ph = np.angle(np.vdot(A1, A2) + np.vdot(B1, B2))
    rot = np.exp(-1j * ph)
    Ha, Hb = (A1 + A2 * rot) / 2 / LVAL, (B1 + B2 * rot) / 2 / LVAL
    na = np.abs(A1 - A2 * rot) ** 2 / 4 + 1e-6  # noise variance of the 2-symbol mean
    nb = np.abs(B1 - B2 * rot) ** 2 / 4 + 1e-6
    sa = np.abs(Ha) ** 2 / np.median(na)
    sb = np.abs(Hb) ** 2 / np.median(nb)
    cfo = ph / (2 * np.pi * 64 / 20e6)
    lvl = 10 * np.log10(np.mean(np.abs(Ha) ** 2 + np.abs(Hb) ** 2) / 2 + 1e-12)
    return Ha * np.conj(Hb), sa, sb, cfo, lvl


UGRID = np.linspace(-1, 1, 2001)


def solve_u(R, w, f_rf, d):
    """Bartlett search over u = sin(theta): the peak, every candidate within 1 dB of it, and the
    quality (|coherent sum| / sum |w R|) at the peak. d None: no geometry, so the phase only."""
    z = w * R
    norm = np.abs(z).sum() + 1e-12
    if d is None:
        return None, [], float(np.abs(z.sum()) / norm), float(np.degrees(np.angle(z.sum())))
    # Re, not |.|: for two elements the steering only turns the common phase of the sum (the bins are
    # within 0.4 % of each other in frequency), so the angle is in its phase. Re(sum z e^{+j..}) is the
    # two-element Bartlett score (a^H R a less the constant |H_A|^2 + |H_B|^2), 1 at a perfect match.
    E = np.exp(2j * np.pi * np.outer(UGRID, f_rf) * d / C)
    P = (E @ z).real / norm
    loc = np.flatnonzero((P >= np.roll(P, 1)) & (P >= np.roll(P, -1)))
    loc = loc[(loc > 0) & (loc < len(P) - 1) | (loc == 0) | (loc == len(P) - 1)]
    best = int(np.argmax(P))
    cands = sorted({float(UGRID[i]) for i in loc if P[i] >= P[best] - 0.1})
    ph = float(np.degrees(np.angle(z.sum())))
    return float(UGRID[best]), cands, float(P[best]), ph


def burst_segments(pw, fs, thr_db=10.0, min_us=16.0):
    win = max(4, int(0.8e-6 * fs))
    p = np.convolve(pw, np.ones(win) / win, mode="same")
    floor = np.percentile(p, 20)
    on = np.concatenate([[False], p > floor * 10 ** (thr_db / 10), [False]])
    e = np.flatnonzero(np.diff(on.astype(np.int8)))
    segs = [(s, t) for s, t in zip(e[::2], e[1::2]) if t - s >= min_us * 1e-6 * fs]
    return segs, floor


def burst_r(a, b, s, t, fs, nfft=64):
    """Welch cross-spectrum of a burst: R per bin (A conj B), per-bin SNR (vs the band's noise)."""
    n = (t - s) // nfft * nfft
    if n < nfft:
        return None
    win = np.hanning(nfft)
    A = np.fft.fft(a[s:s + n].reshape(-1, nfft) * win, axis=1)
    B = np.fft.fft(b[s:s + n].reshape(-1, nfft) * win, axis=1)
    R = (A * np.conj(B)).mean(0)
    pa, pb = (np.abs(A) ** 2).mean(0), (np.abs(B) ** 2).mean(0)
    return R, pa, pb, np.fft.fftfreq(nfft, 1 / fs)


def collect(rec, seconds=None, bursts=False, chunk_s=0.25, thr=0.6):
    """Every L-LTF frame (and, with bursts, every energy burst) as a dict: kind, sample, sub (Hz),
    f_bb (Hz per bin), R (A conj B per bin, no skew or calibration applied), w (per-bin weight), snr,
    cfo, level."""
    fs = rec.fs
    n_all = rec.n if seconds is None else min(rec.n, int(seconds * fs))
    ch = int(chunk_s * fs) // rec.bank_samples * rec.bank_samples
    halves = (-10e6, 10e6) if fs == 40e6 else (0.0,)
    out = []
    for c0 in range(0, n_all - 256, ch):
        a, b = rec.iq(c0, min(ch, n_all - c0))
        for off in halves:
            ya = to_half(a, off, fs) if fs == 40e6 else a - a.mean()
            yb = to_half(b, off, fs) if fs == 40e6 else b - b.mean()
            for i in ltf_detect(ya, yb, thr):
                if i + 128 > len(ya):
                    continue
                R, sa, sb, cfo, lvl = frame_r(ya, yb, i)
                out.append({"kind": "ltf", "sample": c0 + 2 * i, "sub": off, "f_bb": off + USED * 312.5e3, "R": R,
                            "w": sa * sb / (1 + sa + sb), "snr": 10 * np.log10(np.median(np.minimum(sa, sb)) + 1e-12),
                            "cfo": cfo, "level": lvl})
        if bursts:
            a0, b0 = a - a.mean(), b - b.mean()
            segs, floor = burst_segments(np.abs(a0) ** 2 + np.abs(b0) ** 2, fs)
            for s0, t in segs:
                br = burst_r(a0, b0, s0, t, fs)
                if br is None:
                    continue
                R, pa, pb, f_bb = br
                sa, sb = pa / np.percentile(pa, 10) - 1, pb / np.percentile(pb, 10) - 1
                keep = (sa > 3) & (sb > 3) & (np.abs(f_bb) < 18e6)
                if keep.sum() < 3:
                    continue
                w = (sa * sb / (1 + sa + sb))[keep] / np.abs(R[keep]).clip(1e-9)  # R carries power: weight by SNR only
                out.append({"kind": "burst", "sample": c0 + s0, "sub": float(np.mean(f_bb[keep])), "f_bb": f_bb[keep],
                            "R": R[keep], "w": w, "snr": 10 * np.log10(np.median(np.minimum(sa, sb)[keep]) + 1e-12),
                            "cfo": None, "level": 10 * np.log10((pa + pb).mean() / 2 + 1e-12),
                            "dur_us": round((t - s0) / fs * 1e6, 1)})
    return out


def iqk_b_applied(rec):
    return rec.meta.get("rx_iqk", {}).get("b_applied")


def self_calibration(rec, frames, geom, g):
    """Calibrate this recording from the station's reference emitter ([reference] in the geometry: its
    CFO window as heard by this adapter, its azimuth): the A/B delay and the per-bin phase with the
    reference's geometric phase removed. Absorbs every per-bring-up state (RX IQK apply, the 180 deg
    flip: FINDINGS "A/B calibration across bring-ups"). None if the reference is not in the recording."""
    ref = (geom or {}).get("reference")
    if not ref or g is None:
        return None
    lo, hi = next((ad["ref_cfo_khz"] for ad in geom.get("adapter", []) if ad.get("mac", "").lower() == rec.adapter.lower()
                   and "ref_cfo_khz" in ad), ref["cfo_khz"])
    sel = [f for f in frames if f["kind"] == "ltf" and lo <= f["cfo"] / 1e3 <= hi and f["level"] >= ref.get("level_min_db", -1e9)]
    if len(sel) < 5:
        return None
    az = math.radians(ref["azimuth_deg"])
    el = math.radians(ref.get("elevation_deg", 0.0))
    s_ref = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
    u_ref = float(g[1] @ s_ref)
    taus = np.arange(-400, 400.01, 0.5) * 1e-9
    fits = []
    for f in sel:
        z = np.sqrt(f["w"]) * f["R"] / np.abs(f["R"]).clip(1e-12)
        fits.append(taus[int(np.argmax(np.abs(np.exp(2j * np.pi * np.outer(taus, f["f_bb"])) @ z)))])
    tau = float(np.median(fits))
    acc = {}
    for f in sel:
        f_rf = rec.centre_hz + f["f_bb"]
        z = f["w"] * f["R"] * np.exp(2j * np.pi * f["f_bb"] * tau) * np.exp(2j * np.pi * f_rf * g[0] * u_ref / C)
        a = acc.setdefault(f["sub"], [f["f_bb"], np.zeros(len(z), complex)])
        a[1] += z / np.abs(z).clip(1e-12) * np.sqrt(f["w"])
    bins = np.concatenate([v[0] for _, v in sorted(acc.items())])
    ph = np.degrees(np.angle(np.concatenate([v[1] for _, v in sorted(acc.items())])))
    return {"tau_ns": tau * 1e9, "bins_hz": bins.tolist(), "phase_deg": ph.tolist(), "method": "self-reference",
            "frames": len(sel), "u_ref": u_ref}


def analyse(rec, geom=None, cal=None, seconds=None, bursts=False, chunk_s=0.25, thr=0.6, tau=None, emit=print, emit_r=False):
    fs = rec.fs
    if fs != 40e6:
        print(f"warning: {fs/1e6:g} MS/s; the two paths are a coherent pair only where a filter sets the band "
              "(40 MS/s at BW40, 20 MS/s at BW20: FINDINGS)", file=sys.stderr)
    if not rec.has_b:
        raise SystemExit("no path B in this recording (record with --dma 4 --path ab, or --raw)")
    mac = rec.adapter
    g = adapter_geometry(geom, mac) if mac else None
    d = g[0] if g else None
    if g and d > C / (rec.centre_hz + 20e6) / 2:
        print(f"note: {g[2]}: d = {d*100:.2f} cm > lambda/2 = {C/rec.centre_hz/2*100:.2f} cm: angles are ambiguous; "
              "every candidate is listed", file=sys.stderr)
    frames = collect(rec, seconds, bursts, chunk_s, thr)
    entry = self_calibration(rec, frames, geom, g)
    cal_src = "self-reference" if entry else None
    if entry is None and mac:
        entry = cal_entry(cal, mac, rec.centre_hz, fs, iqk_b_applied(rec))
        cal_src = "file (the 180 deg state of this bring-up is not verified)" if entry else None
    if tau is None:
        # uncalibrated: the RX IQK state predicts the delay (measured: -1.5 ns applied, 143 ns not)
        iq = rec.meta.get("rx_iqk", {})
        tau = (entry["tau_ns"] * 1e-9 if entry else
               -0.5e-9 if iq.get("a_applied") == 0 and iq.get("b_applied") == 0 else  # --skip-iqk (measured)
               143e-9 if iq.get("b_applied") == 0 else TAU_DEFAULT)
    if entry:
        print(f"calibration: {cal_src}, tau {tau*1e9:.1f} ns" + (f", {entry['frames']} reference frames" if "frames" in entry else ""),
              file=sys.stderr)
    station = rec.station or (geom or {}).get("station", {}).get("id", "")
    have_time = rec.banks is not None
    for f in frames:
        R = f["R"] * np.exp(2j * np.pi * f["f_bb"] * tau) * np.exp(-1j * cal_phase(entry, f["f_bb"]))
        u, cands, q, ph = solve_u(R, f["w"], rec.centre_hz + f["f_bb"], d)
        r = record(rec, have_time, f["sample"], station, mac, f["sub"], f["kind"], u, cands, q, ph, f["snr"], f["cfo"],
                   f["level"], entry, d)
        r["cal"] = cal_src
        bins = (entry or {}).get("bins_hz") or []
        if bins and (f["f_bb"].min() < min(bins) - 1e6 or f["f_bb"].max() > max(bins) + 1e6):
            # MEASURED: the A/B phase differs between the two 20 MHz halves (the same transmitter read
            # +10.0 and +33.7 deg with the lower half's table extended), so no table reaches past its band
            r["cal"] = f"{cal_src}, but this band is outside it"
            r["uncalibrated"] = True
        if "dur_us" in f:
            r["dur_us"], r["bins"] = f["dur_us"], len(f["f_bb"])
        if emit_r:  # calibrated R per bin for doa_bearing.py: [f_bb Hz, re, im, weight]
            r["r"] = [[float(fb), float(z.real), float(z.imag), float(w)] for fb, z, w in zip(f["f_bb"], R, f["w"])]
        emit(r)
    return len(frames)


def record(rec, have_time, smp, station, mac, off, kind, u, cands, q, ph, snr, cfo, lvl, entry, d):
    r = {"sample": int(smp), "station": station, "adapter": mac, "centre_hz": rec.centre_hz,
         "sub_hz": off, "kind": kind}
    if have_time:
        r["chip_us"] = round(float(rec.chip_us(smp)), 3)
        r["t_mono_ns"] = int(rec.host_ns(smp))
        r["t_wall_ns"] = int(rec.wall_ns(smp))
    r["phase_deg"] = round(float(ph), 2)
    if u is not None:
        r["u"] = round(u, 4)
        r["theta_deg"] = round(math.degrees(math.asin(max(-1, min(1, u)))), 2)
        r["candidates_deg"] = [round(math.degrees(math.asin(max(-1, min(1, x)))), 2) for x in cands]
        r["ambiguous"] = len(cands) > 1
    r["quality"] = round(float(q), 3)
    r["snr_db"] = round(float(snr), 1)
    if cfo is not None:
        r["cfo_khz"] = round(float(cfo) / 1e3, 2)
    r["level_db"] = round(float(lvl), 1)
    r["uncalibrated"] = entry is None
    return r


def main():
    ap = argparse.ArgumentParser(description="per-packet angle of arrival from one 8812BU (see the header)")
    ap.add_argument("prefix")
    ap.add_argument("--geometry", help="station geometry TOML (tools/doa_station.example.toml)")
    ap.add_argument("--cal", help="calibration JSON (tools/bu_cal.py)")
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--bursts", action="store_true", help="also non-Wi-Fi bursts (energy detector)")
    ap.add_argument("--thr", type=float, default=0.6, help="L-LTF correlation threshold")
    ap.add_argument("--tau-ns", type=float, help="A/B skew (B leads A), overrides the calibration")
    ap.add_argument("--out", help="JSON lines file (default stdout)")
    ap.add_argument("--emit-r", action="store_true", help="include the calibrated per-bin R (for doa_bearing.py)")
    a = ap.parse_args()
    rec = Recording(a.prefix)
    geom = load_toml(a.geometry) if a.geometry else None
    cal = json.load(open(a.cal)) if a.cal else None
    f = open(a.out, "w") if a.out else sys.stdout
    n = analyse(rec, geom, cal, a.seconds, a.bursts, thr=a.thr, tau=a.tau_ns * 1e-9 if a.tau_ns else None,
                emit=lambda r: f.write(json.dumps(r) + "\n"), emit_r=a.emit_r)
    print(f"{n} records", file=sys.stderr)


if __name__ == "__main__":
    main()
