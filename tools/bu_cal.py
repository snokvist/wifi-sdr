#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# bu_cal.py — A/B calibration of one 8812BU from a recording of a reference source, and the
# stability of that calibration across recordings.
#
#   tools/bu_cal.py frames PREFIX [--seconds S]
#       Every L-LTF frame on both paths, one line each: half, CFO, level, the A/B delay that best
#       flattens R = H_A conj(H_B) (fit quality 0..1), and the A/B phase. Use it to find the
#       reference source's frames (its CFO against this unit is constant; level helps).
#   tools/bu_cal.py measure PREFIX --cfo LO:HI [--level-min DB] [--u U] [--cal cal.json] [--note TEXT]
#       Calibrate from the frames in that CFO window: the A/B delay tau (median of the per-frame fits)
#       and, after removing it, the per-bin phase offset phi_cal(f_bb) and its mean phi0. The source is
#       at u = sin(theta) from broadside (default 0, broadside; with --u the geometric phase
#       -2 pi f d u / c is removed first, which needs --geometry). Without a source at a known angle
#       the result is a RELATIVE reference (method "reference-unknown-angle"): good for stability
#       tests, not for absolute angles. Merges an entry into cal.json keyed by the efuse MAC.
#   tools/bu_cal.py segments PREFIX --cfo LO:HI [--tau-ns T]
#       A --duty recording (one session, written in segments): tau and phi0 per segment against time;
#       the drift test.
#   tools/bu_cal.py compare PREFIX... --cfo LO:HI [--level-min DB]
#       The same source across recordings (restart, retune, replug, time): tau, phi0 and the per-bin
#       phase change against the first recording, as one JSON line per recording.
#
# Why a known single source, not ambient traffic (FINDINGS "A/B skew and cyclic shift"): an 802.11n/ac
# transmitter with several antennas sends its legacy preamble with per-antenna cyclic shifts (e.g.
# 0/-200 ns for two), so when A and B hear its antennas in different mixes R carries a 200 ns slope that
# is the TRANSMITTER's, not ours (measured: ambient frames cluster at 0 and +200 ns per transmitter).
import argparse, datetime, json, math, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wsdr_rec import Recording
import bu_doa as D

TAUS = np.arange(-400, 400.01, 0.5) * 1e-9


HALF = None  # --half: only this 20 MHz half (Hz), to save time when the source is on one


def frames(rec, seconds=None, chunk_s=0.5):
    """Yield (sample, half Hz, f_bb[52], R[52], w[52], cfo Hz, level dB) for every L-LTF frame."""
    fs = rec.fs
    n_all = rec.n if seconds is None else min(rec.n, int(seconds * fs))
    ch = int(chunk_s * fs) // rec.bank_samples * rec.bank_samples
    for c0 in range(0, n_all - 256, ch):
        a, b = rec.iq(c0, min(ch, n_all - c0))
        for off in ((-10e6, 10e6) if fs == 40e6 else (0.0,)):
            if HALF is not None and off != HALF:
                continue
            ya = D.to_half(a, off, fs) if fs == 40e6 else a - a.mean()
            yb = D.to_half(b, off, fs) if fs == 40e6 else b - b.mean()
            for i in D.ltf_detect(ya, yb):
                if i + 128 > len(ya):
                    continue
                R, sa, sb, cfo, lvl = D.frame_r(ya, yb, i)
                yield c0 + 2 * i, off, off + D.USED * 312.5e3, R, sa * sb / (1 + sa + sb), cfo, lvl


def fit_tau(R, w, f_bb):
    z = np.sqrt(w) * R / np.abs(R).clip(1e-12)
    E = np.exp(2j * np.pi * np.outer(TAUS, f_bb))
    m = np.abs(E @ z) / np.sqrt(w).sum()
    j = int(np.argmax(m))
    return TAUS[j], m[j]


def select(rec, cfo_lo, cfo_hi, level_min, seconds=None):
    out = []
    for smp, off, f_bb, R, w, cfo, lvl in frames(rec, seconds):
        if cfo_lo <= cfo / 1e3 <= cfo_hi and lvl >= level_min:
            out.append((smp, off, f_bb, R, w, cfo, lvl))
    return out


def summarise(sel, tau=None):
    """tau (median per-frame fit unless given), then per half: per-bin phase (weighted circular mean
    over frames of R e^{+j 2 pi f tau}), phi0 (all bins), and the frame-to-frame scatter of the
    per-frame mean phase."""
    fits = np.array([fit_tau(R, w, f_bb) for _, _, f_bb, R, w, _, _ in sel])
    if tau is None:
        tau = float(np.median(fits[:, 0]))
    halves = {}
    per_frame = []
    for smp, off, f_bb, R, w, cfo, lvl in sel:
        Rc = R * np.exp(2j * np.pi * f_bb * tau)
        z = w * Rc / np.abs(Rc).clip(1e-12)
        h = halves.setdefault(off, {"f": f_bb, "z": np.zeros(len(f_bb), complex), "n": 0})
        h["z"] += z
        h["n"] += 1
        per_frame.append((smp, off, np.angle(z.sum())))
    allz = sum(h["z"].sum() for h in halves.values())
    pf = np.array([p for _, _, p in per_frame])
    pf_dev = np.angle(np.exp(1j * (pf - np.angle(allz))))
    return {
        "tau_ns": round(tau * 1e9, 2),
        "tau_fit_iqr_ns": [round(float(np.percentile(fits[:, 0], q)) * 1e9, 2) for q in (25, 75)],
        "tau_fit_quality_median": round(float(np.median(fits[:, 1])), 3),
        "phi0_deg": round(math.degrees(np.angle(allz)), 2),
        "frame_phase_std_deg": round(math.degrees(float(np.sqrt(np.mean(pf_dev ** 2)))), 2),
        "frames": len(sel),
        "halves": {f"{off/1e6:+.0f}MHz": {"bins_hz": h["f"].tolist(), "phase_deg": np.degrees(np.angle(h["z"])).round(2).tolist(),
                                         "coherence": round(float(np.abs(h["z"].sum()) / np.abs(h["z"]).sum()), 3), "frames": h["n"]}
                   for off, h in sorted(halves.items())},
    }


def cmd_frames(a):
    rec = Recording(a.prefix)
    for smp, off, f_bb, R, w, cfo, lvl in frames(rec, a.seconds):
        tau, q = fit_tau(R, w, f_bb)
        print(json.dumps({"sample": int(smp), "half_mhz": off / 1e6, "cfo_khz": round(float(cfo) / 1e3, 2), "level_db": round(float(lvl), 1),
                          "tau_ns": round(tau * 1e9, 1), "fit": round(float(q), 3),
                          "phase_deg": round(math.degrees(np.angle((w * R * np.exp(2j * np.pi * f_bb * tau)).sum())), 1)}))


def parse_cfo(s):
    lo, hi = s.split(":")
    return float(lo), float(hi)


def cmd_measure(a):
    rec = Recording(a.prefix)
    lo, hi = parse_cfo(a.cfo)
    sel = select(rec, lo, hi, a.level_min, a.seconds)
    if len(sel) < 5:
        raise SystemExit(f"only {len(sel)} frames in CFO {a.cfo} kHz, level >= {a.level_min} dB")
    if a.u is not None:
        geom = D.load_toml(a.geometry) if a.geometry else None
        g = D.adapter_geometry(geom, rec.adapter)
        if not g:
            raise SystemExit("--u needs --geometry with this adapter's antenna positions")
        sel = [(s, o, f, R * np.exp(2j * np.pi * (rec.centre_hz + f) * g[0] * a.u / D.C), w, c, l) for s, o, f, R, w, c, l in sel]
    s = summarise(sel)
    bins, ph = [], []
    for h in s["halves"].values():
        bins += h["bins_hz"]
        ph += h["phase_deg"]
    entry = {"centre_hz": rec.centre_hz, "fs": rec.fs, "bw_mhz": rec.meta.get("bw_mhz"), "tau_ns": s["tau_ns"],
             "phi0_deg": s["phi0_deg"], "bins_hz": bins, "phase_deg": ph,
             "method": "known-angle" if a.u is not None else "reference-unknown-angle", "u": a.u,
             "frames": s["frames"], "frame_phase_std_deg": s["frame_phase_std_deg"],
             "tau_fit_iqr_ns": s["tau_fit_iqr_ns"], "source": {"cfo_khz": [lo, hi], "level_min_db": a.level_min},
             "rx_iqk_b_applied": rec.meta.get("rx_iqk", {}).get("b_applied"),
             "recording": os.path.basename(a.prefix), "date": datetime.datetime.now().isoformat(timespec="seconds"),
             "note": a.note or ""}
    mac = rec.adapter.lower()
    print(json.dumps({k: v for k, v in entry.items() if k not in ("bins_hz", "phase_deg")}))
    if a.cal:
        cal = json.load(open(a.cal)) if os.path.exists(a.cal) else {"format": "wsdr-doa-cal", "version": 1, "units": {}}
        ents = cal["units"].setdefault(mac, {"entries": []})["entries"]
        ents[:] = [e for e in ents if not (e["centre_hz"] == entry["centre_hz"] and e["fs"] == entry["fs"])]
        ents.append(entry)
        with open(a.cal, "w") as f:
            json.dump(cal, f, indent=1)
        print(f"wrote {a.cal}: {mac} at {entry['centre_hz']/1e6:.0f} MHz, {entry['fs']/1e6:g} MS/s", file=sys.stderr)


def cmd_compare(a):
    lo, hi = parse_cfo(a.cfo)
    ref = None
    for p in a.prefix:
        rec = Recording(p)
        sel = select(rec, lo, hi, a.level_min, a.seconds)
        if len(sel) < 3:
            print(json.dumps({"recording": os.path.basename(p), "frames": len(sel)}))
            continue
        s = summarise(sel, tau=a.tau_ns * 1e-9 if a.tau_ns is not None else None)
        line = {"recording": os.path.basename(p), "frames": s["frames"], "tau_ns": s["tau_ns"], "phi0_deg": s["phi0_deg"],
                "frame_phase_std_deg": s["frame_phase_std_deg"]}
        if rec.banks is not None:
            line["t_wall"] = datetime.datetime.fromtimestamp(rec.wall_ns(sel[0][0]) / 1e9).isoformat(timespec="seconds")
        if ref is None:
            ref = s
        else:
            line["dphi0_deg"] = round(float(np.degrees(np.angle(np.exp(1j * np.radians(s["phi0_deg"] - ref["phi0_deg"]))))), 2)
            per = {}
            for k, h in s["halves"].items():
                if k in ref["halves"]:
                    d = np.angle(np.exp(1j * np.radians(np.array(h["phase_deg"]) - np.array(ref["halves"][k]["phase_deg"]))))
                    per[k] = {"mean_deg": round(float(np.degrees(np.angle(np.exp(1j * d).mean()))), 2),
                              "spread_deg": round(float(np.degrees(np.std(d))), 2)}
            line["per_bin_change"] = per
        print(json.dumps(line))
        sys.stdout.flush()


def cmd_segments(a):
    """A --duty recording: the reference's tau and phi0 per written segment, against time."""
    rec = Recording(a.prefix)
    lo, hi = parse_cfo(a.cfo)
    sel = select(rec, lo, hi, a.level_min, a.seconds)
    seq = rec.banks["seq"].astype(np.int64)
    starts = np.concatenate([[0], np.flatnonzero(np.diff(seq) != 1) + 1])
    ends = np.concatenate([starts[1:], [len(seq)]])
    t0 = None
    for s0, e0 in zip(starts, ends):
        lo_s, hi_s = s0 * rec.bank_samples, e0 * rec.bank_samples
        part = [f for f in sel if lo_s <= f[0] < hi_s]
        chip = rec.chip_us(lo_s) / 1e6
        t0 = chip if t0 is None else t0
        if len(part) < 3:
            print(json.dumps({"t_s": round(chip - t0, 1), "frames": len(part)}))
            continue
        sm = summarise(part, tau=a.tau_ns * 1e-9 if a.tau_ns is not None else None)
        print(json.dumps({"t_s": round(chip - t0, 1), "frames": sm["frames"], "tau_ns": sm["tau_ns"], "phi0_deg": sm["phi0_deg"],
                          "frame_phase_std_deg": sm["frame_phase_std_deg"]}))
        sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description="8812BU A/B calibration (see the header)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("frames"); f.add_argument("prefix"); f.add_argument("--seconds", type=float)
    m = sp.add_parser("measure"); m.add_argument("prefix")
    c = sp.add_parser("compare"); c.add_argument("prefix", nargs="+")
    g = sp.add_parser("segments"); g.add_argument("prefix")
    g.add_argument("--tau-ns", type=float, help="use this delay for every segment (default: each its own fit)")
    for p in (f, m, c, g):
        p.add_argument("--half", type=float, help="only the 20 MHz half at this offset, MHz (-10 or 10)")
    for p in (m, c, g):
        p.add_argument("--cfo", required=True, help="the reference source's CFO window, kHz LO:HI")
        p.add_argument("--level-min", type=float, default=-1e9)
        p.add_argument("--seconds", type=float)
    m.add_argument("--u", type=float, help="the source's u = sin(theta) from broadside (needs --geometry)")
    m.add_argument("--geometry"); m.add_argument("--cal"); m.add_argument("--note")
    c.add_argument("--tau-ns", type=float, help="use this delay for every recording (default: each its own fit)")
    a = ap.parse_args()
    global HALF
    HALF = a.half * 1e6 if a.half is not None else None
    {"frames": cmd_frames, "measure": cmd_measure, "compare": cmd_compare, "segments": cmd_segments}[a.cmd](a)


if __name__ == "__main__":
    main()
