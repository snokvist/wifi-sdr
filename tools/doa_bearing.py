#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# doa_bearing.py — fuse the per-adapter interferometer measurements of one station into one bearing
# per packet: any number of adapters, any geometry (an L or a cross resolves front from back).
#
#   tools/doa_bearing.py --run OUT_DIR/RUNID.manifest.json [--xcorr] [--out FILE.jsonl]
#       Runs bu_doa.py --emit-r on each recording of the run (kept as PREFIX.doa.jsonl), then fuses,
#       with the geometry the run was recorded with.
#   tools/doa_bearing.py --geometry station.toml A.doa.jsonl [B.doa.jsonl ...] [--out FILE.jsonl]
#       The same from bu_doa.py --emit-r outputs.
#
# Pairing: the same packet on several adapters is found by its host time (each recording's chip clock
# mapped to CLOCK_MONOTONIC, tools/wsdr_rec.py): first within --tol-us (default 200), then, with the
# median offset between each adapter and the first removed, within --tol2-us (default 20). --xcorr
# (with --run) then cross-correlates the packet's preamble envelope (path A, +-16 us) between the
# recordings and reports the residual offset (dt_xcorr_ns: the sample-level alignment stage 3's TDOA
# needs; a large one means a wrong pairing).
#
# Bearing: no phase is combined across adapters (separate crystals). Per adapter j, its calibrated
# A conj B per bin z_k scores an azimuth alpha by the Bartlett match
#   P_j(alpha) = Re(sum_k z_k exp(+j 2 pi f_k d_j u_j(alpha) / c)) / sum_k |z_k|,  u_j = b_j . s(alpha)
# (b_j: unit baseline A->B, s: unit direction to the source in the horizontal plane, alpha
# counter-clockwise from the station's x axis; Re, not |.|: with two elements the steering only turns
# the sum's common phase), and the station's score is the mean of the P_j. The peak is the azimuth; the
# confidence is its score (1: every adapter's every bin agrees), the margin its lead over the best
# azimuth more than 20 deg away (< 0.05: ambiguous, both reported).
# One adapter alone cannot tell front from back: its two mirror azimuths score the same.
import argparse, json, math, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bu_doa as D

AZ = np.radians(np.arange(0, 360, 0.25))


def baselines(geom):
    out = {}
    for a in geom.get("adapter", []):
        pa, pb = np.array(a["ant_a"], float), np.array(a["ant_b"], float)
        v = pb - pa
        out[a["mac"].lower()] = (float(np.linalg.norm(v)), v / np.linalg.norm(v), a.get("label", a["mac"]))
    return out


def adapter_score(rec, base, centre_hz):
    """P_j(alpha) over the azimuth grid for one adapter's record (with "r")."""
    d, b, _ = base
    r = np.array(rec["r"], float)
    f_rf = centre_hz + r[:, 0]
    z = (r[:, 1] + 1j * r[:, 2]) * r[:, 3]
    u = b[0] * np.cos(AZ) + b[1] * np.sin(AZ)  # horizontal plane
    E = np.exp(2j * np.pi * np.outer(u, f_rf) * d / D.C)
    return (E @ z).real / (np.abs(z).sum() + 1e-12)  # Re: two elements (bu_doa.solve_u)


def solve(recs, bases):
    """recs: {mac: record}. Returns the fused result."""
    P = np.zeros(len(AZ))
    per = {}
    for mac, r in recs.items():
        pj = adapter_score(r, bases[mac], r["centre_hz"])
        P += pj
        per[mac] = round(float(np.degrees(AZ[int(np.argmax(pj))])), 2)
    P /= len(recs)
    i = int(np.argmax(P))
    far = np.abs(np.angle(np.exp(1j * (AZ - AZ[i])))) > np.radians(20)
    j = int(np.argmax(np.where(far, P, -1)))
    margin = float(P[i] - P[j])
    cands = [round(float(np.degrees(AZ[i])), 2)]
    if margin < 0.05:
        cands.append(round(float(np.degrees(AZ[j])), 2))
    return {"azimuth_deg": cands[0], "candidates_deg": cands, "ambiguous": margin < 0.05,
            "confidence": round(float(P[i]), 3), "margin": round(margin, 3), "per_adapter_peak_deg": per}


def pair(by_mac, tol_us, tol2_us):
    """Group records of the same packet: lists of {mac: record}, keyed on the first adapter's records."""
    macs = list(by_mac)
    ref = by_mac[macs[0]]
    t = {m: np.array([r["t_mono_ns"] for r in by_mac[m]], np.int64) for m in macs}
    order = {m: np.argsort(t[m]) for m in macs}
    ts = {m: t[m][order[m]] for m in macs}

    def nearest(m, x, sub):
        k = np.searchsorted(ts[m], x)
        best = None
        for c in (k - 2, k - 1, k, k + 1):
            if 0 <= c < len(ts[m]):
                r = by_mac[m][order[m][c]]
                if r["sub_hz"] == sub and r["kind"] == "ltf" and (best is None or abs(ts[m][c] - x) < abs(best[0])):
                    best = (int(ts[m][c] - x), r)
        return best

    offs = {}
    for m in macs[1:]:  # pass 1: the offset of each adapter's host-time estimate against the first
        dts = [b[0] for r in ref if r["kind"] == "ltf" for b in [nearest(m, r["t_mono_ns"], r["sub_hz"])]
               if b and abs(b[0]) < tol_us * 1e3]
        offs[m] = int(np.median(dts)) if dts else 0
    groups = []
    for r in ref:
        g = {macs[0]: r}
        dt = {}
        if r["kind"] == "ltf":
            for m in macs[1:]:
                b = nearest(m, r["t_mono_ns"] + offs[m], r["sub_hz"])
                if b and abs(b[0]) < tol2_us * 1e3:
                    g[m] = b[1]
                    dt[m] = round((b[0] + offs[m]) / 1e3, 2)
        groups.append((g, dt))
    return groups, {m: round(o / 1e3, 2) for m, o in offs.items()}


def xcorr_dt(recs_by_mac, g, half=16e-6):
    """Fine offset (ns) of the packet between the first adapter's recording and each other one: the
    envelope cross-correlation of path A around it (upsampled x8)."""
    macs = list(g)
    r0 = recs_by_mac[macs[0]]
    fs = r0.fs
    n = int(half * fs)
    a0, _ = r0.iq(max(0, g[macs[0]]["sample"] - n), 2 * n)
    out = {}
    for m in macs[1:]:
        r1 = recs_by_mac[m]
        a1, _ = r1.iq(max(0, g[m]["sample"] - n), 2 * n)
        e0, e1 = np.abs(a0 - a0.mean()), np.abs(a1 - a1.mean())
        if len(e0) != len(e1):
            continue
        c = np.fft.irfft(np.fft.rfft(e1 - e1.mean(), 8 * len(e1)) * np.conj(np.fft.rfft(e0 - e0.mean(), 8 * len(e0))))
        k = int(np.argmax(c))
        if k > len(c) // 2:
            k -= len(c)
        # sample offset between the packet's starts in the two files, beyond the detected starts
        out[m] = round(k / 8 / fs * 1e9, 1)
    return out


def main():
    ap = argparse.ArgumentParser(description="fuse per-adapter DoA into bearings (see the header)")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--run", help="a doa_record.py manifest")
    ap.add_argument("--geometry")
    ap.add_argument("--cal", help="calibration JSON for bu_doa.py (when the station has no reference)")
    ap.add_argument("--tol-us", type=float, default=200)
    ap.add_argument("--tol2-us", type=float, default=20)
    ap.add_argument("--xcorr", action="store_true")
    ap.add_argument("--min-quality", type=float, default=0.0, help="skip adapter records below this quality")
    ap.add_argument("--out")
    a = ap.parse_args()
    recs_by_mac = {}
    if a.run:
        man = json.load(open(a.run))
        geom = man["config"]
        files = []
        for ad in man["adapters"]:
            out = ad["prefix"] + ".doa.jsonl"
            if not os.path.exists(out) or os.path.getsize(out) == 0:
                cmd = [sys.executable, os.path.join(HERE, "bu_doa.py"), ad["prefix"], "--emit-r", "--out", out,
                       "--geometry", os.path.join(os.path.dirname(a.run), man["run_id"] + ".station.toml")]
                if a.cal:
                    cmd += ["--cal", a.cal]
                try:
                    subprocess.run(cmd, check=True)
                except subprocess.CalledProcessError:
                    if os.path.exists(out):
                        os.remove(out)  # no half-written analysis left to be reused
                    raise
            files.append(out)
            if a.xcorr:
                from wsdr_rec import Recording
                recs_by_mac[ad["mac"].lower()] = Recording(ad["prefix"])
    else:
        if not a.geometry or not a.files:
            raise SystemExit("--run MANIFEST, or --geometry TOML with bu_doa.py --emit-r outputs")
        geom = D.load_toml(a.geometry)
        files = a.files
    bases = baselines(geom)
    by_mac = {}
    for fn in files:
        for line in open(fn):
            r = json.loads(line)
            if "r" not in r:
                raise SystemExit(f"{fn}: no per-bin R (run bu_doa.py with --emit-r)")
            if r.get("quality", 1) >= a.min_quality:
                by_mac.setdefault(r["adapter"].lower(), []).append(r)
    missing = [m for m in by_mac if m not in bases]
    if missing:
        raise SystemExit(f"no geometry for {missing}")
    groups, offs = pair(by_mac, a.tol_us, a.tol2_us)
    st = geom.get("station", {})
    heading = st.get("heading_deg")
    f = open(a.out, "w") if a.out else sys.stdout
    n_multi = 0
    for g, dt in groups:
        res = solve(g, bases)
        r0 = next(iter(g.values()))
        out = {"t_mono_ns": r0.get("t_mono_ns"), "t_wall_ns": r0.get("t_wall_ns"), "station": st.get("id", r0.get("station")),
               "centre_hz": r0["centre_hz"], "sub_hz": r0["sub_hz"], "adapters": list(g), "dt_us": dt} | res
        if heading is not None:
            out["bearing_deg"] = [round((heading - c) % 360, 2) for c in res["candidates_deg"]]
        out["cfo_khz"], out["level_db"], out["snr_db"] = r0.get("cfo_khz"), r0.get("level_db"), r0.get("snr_db")
        if a.xcorr and len(g) > 1:
            out["dt_xcorr_ns"] = xcorr_dt(recs_by_mac, g)
        n_multi += len(g) > 1
        f.write(json.dumps(out) + "\n")
    print(f"{len(groups)} packets, {n_multi} seen by more than one adapter; host-time offsets vs the first adapter (us): {offs}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
