#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# doa_survey.py — what is transmitting around one 8812BU station, where in the spectrum, and from which
# direction: a channel scan, an emitter inventory and a self-contained HTML report.
#
#   sudo tools/doa_survey.py record station.toml [--channels 36,44,...] [--dwell 1.5] [--cycles 1] [--run-id ID]
#       One wsdr_probe stream session on the station's first [[adapter]], --scan over the channels (40 MHz
#       blocks, primary channel numbers), --dwell seconds each, --cycles times round. One session keeps the
#       A/B calibration state across the retunes (FINDINGS). Writes OUT_DIR/RUNID-rK.* and RUNID.survey.json.
#   tools/doa_survey.py analyze OUT_DIR/RUNID [--geometry station.toml] [--no-bursts] [--delete-raw]
#       bu_doa.py on every dwell (Wi-Fi frames by their L-LTF; with bursts, any other energy burst), then
#       emitters: Wi-Fi transmitters by carrier offset in ppm per 40 MHz block (a crystal's fingerprint;
#       measured: one transmitter's frames within ~0.5 ppm), other bursts by sub-band and width. Writes
#       RUNID.detections.jsonl, RUNID.emitters.json and RUNID.survey.html.
#   tools/doa_survey.py report OUT_DIR/RUNID       the emitters and the HTML again, from the saved detections
#   tools/doa_survey.py html RUNID.emitters.json [--out FILE.html]
#
# Bearings are relative unless the station config has a [reference] heard on that block: the A/B
# hardware phase offset differs per channel and by 180 deg between bring-ups (FINDINGS "A/B
# calibration across bring-ups"), so uncalibrated bearings compare only within one block of one run.
# One adapter is one baseline: theta is from broadside, +-90 deg, and front and back are not told apart.
import argparse, datetime, glob, json, math, os, shutil, subprocess, sys, tomllib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# 40 MHz blocks (primary channel, secondary above): 2.4 GHz 2402-2482 MHz, 5 GHz UNII-1 to UNII-3
DEFAULT_CHANNELS = [1, 9, 36, 44, 52, 60, 100, 108, 116, 124, 132, 140, 149, 157]
FS = 40e6


def ch_of(f_hz):
    f = f_hz / 1e6
    return int(round((f - 2407) / 5)) if f < 2500 else int(round((f - 5000) / 5))


# ---------------------------------------------------------------------------------------------- record
def cmd_record(a):
    import doa_record as R
    cfg = tomllib.load(open(a.config, "rb"))
    st, cap = cfg.get("station", {}), cfg.get("capture", {})
    probe = cap.get("probe", "build/wsdr_probe")
    probe = probe if os.path.isabs(probe) else os.path.join(REPO, probe)
    want = cfg.get("adapter", [])
    if not want:
        raise SystemExit("no [[adapter]] in the config")
    found = R.identify(R.sysfs_adapters(), probe)
    x = next((f for f in found if f.get("mac", "").lower() == want[0]["mac"].lower()), None)
    if x is None:
        raise SystemExit(f"{want[0]['mac']} not plugged in (or not identified); present: {[f.get('mac') for f in found]}")
    chans = [int(c) for c in a.channels.split(",")] if a.channels else DEFAULT_CHANNELS
    runs = len(chans) * a.cycles
    out_dir = a.out_dir or cap.get("out_dir", "/dev/shm/doa")
    os.makedirs(out_dir, exist_ok=True)
    need = runs * a.dwell * FS * 6.25  # pk48's worst case (12 bits per field + the widths); ~2.9 typical
    free = shutil.disk_usage(out_dir).free
    if need > 0.9 * free:
        raise SystemExit(f"{need/1e9:.1f} GB of raw IQ at most, {free/1e9:.1f} GB free in {out_dir}: fewer channels, a shorter dwell, "
                         "or analyse with --delete-raw between surveys")
    if os.geteuid() != 0:
        raise SystemExit("run as root (USB access)")
    run_id = a.run_id or "survey-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    prefix = os.path.join(out_dir, run_id)
    cmd = [probe, "stream", "--pid", hex(x["pid"]), "--bus", str(x["bus"]), "--port", x["port"],
           "--channel", str(chans[0]), "--bw", "40", "--rate", "1", "--dfir", "40", "--dma", "4", "--path", "ab",
           "--seconds", str(a.dwell), "--raw", "--station", st.get("id", ""), "--scan", ",".join(map(str, chans)),
           "--repeat", str(runs), "--out", prefix]
    if cap.get("skip_iqk"):
        cmd.append("--skip-iqk")
    t0 = datetime.datetime.now().isoformat(timespec="seconds")
    with open(prefix + ".log", "w") as log:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=log, text=True)
    summ = [json.loads(l) for l in p.stdout.splitlines() if l.startswith('{"ev":"stream"')]
    man = {"format": "wsdr-doa-survey", "version": 1, "run_id": run_id, "started": t0, "station": st,
           "config_file": os.path.abspath(a.config), "config": cfg, "adapter": x, "channels": chans,
           "dwell_s": a.dwell, "cycles": a.cycles, "cmd": " ".join(cmd), "rc": p.returncode,
           "runs": [{"prefix": f"{run_id}-r{k}", "channel": chans[k % len(chans)],
                     "ok": bool(summ[k].get("ok")) if k < len(summ) else False} for k in range(runs)]}
    with open(prefix + ".survey.json", "w") as f:
        json.dump(man, f, indent=1)
    if os.environ.get("SUDO_UID"):
        for fn in glob.glob(prefix + "*"):
            os.chown(fn, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
    bad = [r["prefix"] for r in man["runs"] if not r["ok"]]
    print(f"{'ok' if not bad else 'FAILED: ' + ', '.join(bad)}: {prefix}.survey.json ({runs} dwells)")
    sys.exit(1 if bad else 0)


# --------------------------------------------------------------------------------------------- analyze
def clusters1d(x, bw=0.2, tol=0.6, min_n=3):
    """Peaks of a Gaussian KDE of x (ppm); each value goes to the nearest peak within tol, else -1."""
    x = np.asarray(x, float)
    if len(x) == 0:
        return np.array([], int), np.array([])
    g = np.arange(x.min() - 1, x.max() + 1, bw / 10)
    dens = np.zeros_like(g)
    for c in range(0, len(x), 512):
        dens += np.exp(-0.5 * ((g[:, None] - x[None, c:c + 512]) / bw) ** 2).sum(1)
    pk = np.flatnonzero((dens >= np.roll(dens, 1)) & (dens > np.roll(dens, -1)))
    pk = pk[dens[pk] >= 0.5 * min_n]
    if len(pk) == 0:
        return np.full(len(x), -1), np.array([])
    peaks = g[pk]
    d = np.abs(x[:, None] - peaks[None, :])
    lab = np.argmin(d, 1)
    lab[d[np.arange(len(x)), lab] > tol] = -1
    counts = np.bincount(lab[lab >= 0], minlength=len(peaks))
    keep = np.flatnonzero(counts >= min_n)
    remap = np.full(len(peaks), -1)
    remap[keep] = np.arange(len(keep))
    return np.where(lab >= 0, remap[lab], -1), peaks[keep]


def bearing_summary(ds):
    """Median bearing over the usable detections (one candidate, quality >= 0.5, not at the edge of the
    search), its spread (IQR); else the most common candidate set, or why there is no bearing."""
    has = [d for d in ds if "u" in d]
    edge = [d for d in has if abs(d["u"]) >= 0.995]  # pinned at +-90: the phase is outside +-k d (at 2.4 GHz
    # with 3 cm only +-87 deg), so the offset of an uncalibrated block, or a bad detection
    use = [d for d in has if not d.get("ambiguous") and d["quality"] >= 0.5 and abs(d["u"]) < 0.995]
    amb = [d for d in has if d.get("ambiguous")]
    out = {"n_usable": len(use), "n_ambiguous": len(amb), "n_edge": len(edge)}
    if len(use) >= max(2, 0.2 * len(has)):
        th = np.array([d["theta_deg"] for d in use])
        out.update(theta_deg=round(float(np.median(th)), 1),
                   theta_iqr_deg=round(float(np.percentile(th, 75) - np.percentile(th, 25)), 1),
                   quality=round(float(np.median([d["quality"] for d in use])), 2))
        if out["theta_iqr_deg"] > 30:  # bursts carry no carrier offset to split them: several sources mixed
            out["bearing_note"] = "wide spread: likely several sources"
    elif len(edge) > len(has) / 2:
        out["bearing_note"] = "out of range"
    elif amb:
        c = [tuple(d["candidates_deg"]) for d in amb]
        out["candidates_deg"] = list(max(set(c), key=c.count))
    else:
        out["bearing_note"] = "low quality"
    return out


def summarise(e, ds, dwell_by_block):
    t = [d["t_wall_ns"] for d in ds if "t_wall_ns" in d]
    lv = np.array([d["level_db"] for d in ds])
    e.update(n=len(ds), per_s=round(len(ds) / max(dwell_by_block.get(e["block_mhz"], 1e-9), 1e-9), 1),
             level_db=round(float(np.median(lv)), 1), level_max_db=round(float(lv.max()), 1),
             snr_db=round(float(np.median([d["snr_db"] for d in ds])), 1),
             first=min(t) if t else None, last=max(t) if t else None,
             calibrated=not any(d.get("uncalibrated") for d in ds))
    e.update(bearing_summary(ds))
    return e


def cmd_analyze(a):
    import bu_doa as D
    from wsdr_rec import Recording
    base = a.run
    man = json.load(open(base + ".survey.json")) if os.path.exists(base + ".survey.json") else None
    prefixes = ([os.path.join(os.path.dirname(base), r["prefix"]) for r in man["runs"]] if man
                else sorted(p[:-5] for p in glob.glob(base + "-r*.json")))
    geom_path = a.geometry or (man or {}).get("config_file")
    geom = tomllib.load(open(geom_path, "rb")) if geom_path and os.path.exists(geom_path) else (man or {}).get("config")
    dets, dwell_by_block, blocks = [], {}, []
    for k, p in enumerate(prefixes):
        if not os.path.exists(p + ".json"):
            continue
        rec = Recording(p)
        out = []
        D.analyse(rec, geom, None, None, not a.no_bursts, emit=out.append)
        blk = int(round(rec.centre_hz / 1e6))
        dur = rec.n / rec.fs
        dwell_by_block[blk] = dwell_by_block.get(blk, 0) + dur
        blocks.append({"run": k, "block_mhz": blk, "channel": ch_of(rec.centre_hz - 10e6), "seconds": round(dur, 3),
                       "ltf": sum(r["kind"] == "ltf" for r in out), "bursts": sum(r["kind"] == "burst" for r in out),
                       "rx_iqk": rec.meta.get("rx_iqk")})
        # bursts that are a detected Wi-Fi frame (its L-LTF inside the burst) are dropped: the frame carries it
        ltf_s = np.sort([r["sample"] for r in out if r["kind"] == "ltf"])
        for r in out:
            r["run"], r["block_mhz"] = k, blk
            if r["kind"] == "burst":
                s, e = r["sample"] - int(40e-6 * FS), r["sample"] + int(r["dur_us"] * 1e-6 * FS)
                i = np.searchsorted(ltf_s, s)
                if i < len(ltf_s) and ltf_s[i] <= e:
                    continue
                r["bw_mhz"] = round(r["bins"] * FS / 64 / 1e6, 1)
            dets.append(r)
        print(f"{os.path.basename(p)}: {blk} MHz, {blocks[-1]['ltf']} Wi-Fi frames, {blocks[-1]['bursts']} bursts",
              file=sys.stderr)
        if a.delete_raw:
            for ext in (".pk48", ".u64", ".cs16", "-b.cs16"):
                if os.path.exists(p + ext):
                    os.remove(p + ext)
    with open(base + ".detections.jsonl", "w") as f:
        for r in dets:
            f.write(json.dumps(r) + "\n")
    with open(base + ".blocks.json", "w") as f:
        json.dump(blocks, f, indent=1)
    report(base, geom, man)


def cmd_report(a):
    base = a.run
    man = json.load(open(base + ".survey.json")) if os.path.exists(base + ".survey.json") else None
    geom_path = a.geometry or (man or {}).get("config_file")
    geom = tomllib.load(open(geom_path, "rb")) if geom_path and os.path.exists(geom_path) else (man or {}).get("config")
    report(base, geom, man)


def report(base, geom, man):
    """Emitters from RUNID.detections.jsonl and RUNID.blocks.json: RUNID.emitters.json and the HTML."""
    dets = [json.loads(l) for l in open(base + ".detections.jsonl")]
    blocks = json.load(open(base + ".blocks.json"))
    dwell_by_block = {}
    for b in blocks:
        dwell_by_block[b["block_mhz"]] = dwell_by_block.get(b["block_mhz"], 0) + b["seconds"]
    emitters = []
    for blk in sorted({d["block_mhz"] for d in dets}):
        # Wi-Fi: one emitter per crystal (ppm cluster) per block; a 40/80 MHz frame shows in both halves at
        # once, so a frame seen in both halves within 2 us with the same ppm counts once
        L = [d for d in dets if d["block_mhz"] == blk and d["kind"] == "ltf"]
        for d in L:
            d["ppm"] = d["cfo_khz"] * 1e3 / (d["centre_hz"] + d["sub_hz"]) * 1e6
        lab, peaks = clusters1d([d["ppm"] for d in L])
        for c, pk in enumerate(peaks):
            ds = sorted((d for d, l in zip(L, lab) if l == c), key=lambda d: (d["run"], d["sample"]))
            uniq, subs = [], set()
            for d in ds:
                subs.add(int(round((d["centre_hz"] + d["sub_hz"]) / 1e6)))
                if uniq and uniq[-1]["run"] == d["run"] and abs(uniq[-1]["sample"] - d["sample"]) < 2e-6 * FS:
                    uniq[-1]["wide"] = True
                    continue
                uniq.append(d)
            e = {"kind": "wifi", "block_mhz": blk, "ppm": round(float(pk), 2),
                 "cfo_khz": round(float(np.median([d["cfo_khz"] for d in ds])), 1),
                 "subchannels_mhz": sorted(subs), "channels": sorted({ch_of(s * 1e6) for s in subs}),
                 "wide_frames": sum(bool(d.get("wide")) for d in uniq)}
            emitters.append(summarise(e, uniq, dwell_by_block))
        # other bursts: by sub-band (2.5 MHz) and width class
        Bs = [d for d in dets if d["block_mhz"] == blk and d["kind"] == "burst"]
        groups = {}
        for d in Bs:
            wcls = "narrow" if d["bw_mhz"] < 5 else "medium" if d["bw_mhz"] < 12 else "wide"
            groups.setdefault((round(d["sub_hz"] / 2.5e6) * 2.5, wcls), []).append(d)
        for (sub, wcls), ds in sorted(groups.items()):
            if len(ds) < 3:
                continue
            f = blk + sub
            e = {"kind": "burst", "block_mhz": blk, "f_mhz": round(f, 1), "channels": [ch_of(f * 1e6)],
                 "width": wcls, "bw_mhz": round(float(np.median([d["bw_mhz"] for d in ds])), 1),
                 "dur_us": round(float(np.median([d["dur_us"] for d in ds])), 1),
                 # ~17 MHz wide bursts are mostly Wi-Fi frames whose L-LTF was missed (weak, or DSSS on 2.4 GHz)
                 "likely": "Wi-Fi (L-LTF missed) or DSSS" if wcls == "wide" else "non-Wi-Fi (BLE, RC, video, ...)" if wcls == "narrow" else "unknown"}
            emitters.append(summarise(e, ds, dwell_by_block))
    for i, e in enumerate(sorted(emitters, key=lambda e: -e["level_db"])):
        e["id"] = f"E{i + 1}"
    emitters.sort(key=lambda e: int(e["id"][1:]))
    # the same crystal on two blocks (a dual-band AP): ppm within 0.3
    wifi = [e for e in emitters if e["kind"] == "wifi"]
    for e in wifi:
        e["same_crystal_as"] = [o["id"] for o in wifi if o is not e and o["block_mhz"] != e["block_mhz"] and abs(o["ppm"] - e["ppm"]) < 0.3]
    res = {"format": "wsdr-doa-emitters", "version": 1, "run_id": os.path.basename(base),
           "station": (man or {}).get("station") or (geom or {}).get("station", {}),
           "adapter": (man or {}).get("adapter", {}).get("mac") or (dets[0]["adapter"] if dets else ""),
           "started": (man or {}).get("started"), "blocks": blocks, "emitters": emitters,
           "calibrated_blocks": sorted({e["block_mhz"] for e in emitters if e["calibrated"]}),
           "geometry_d_m": geom and next((float(np.linalg.norm(np.subtract(ad["ant_b"], ad["ant_a"])))
                                          for ad in geom.get("adapter", [])), None)}
    with open(base + ".emitters.json", "w") as f:
        json.dump(res, f, indent=1)
    html = render(res)
    with open(base + ".survey.html", "w") as f:
        f.write(html)
    print(f"{len(emitters)} emitters ({len(wifi)} Wi-Fi) in {len(blocks)} dwells: {base}.emitters.json, {base}.survey.html")


def cmd_html(a):
    res = json.load(open(a.emitters))
    out = a.out or a.emitters.replace(".emitters.json", ".survey.html")
    with open(out, "w") as f:
        f.write(render(res))
    print(out)


# ------------------------------------------------------------------------------------------------ html
def render(res):
    tpl = open(os.path.join(HERE, "doa_survey.html")).read()
    return tpl.replace("/*DATA*/null", json.dumps(res).replace("</", "<\\/"))


def main():
    ap = argparse.ArgumentParser(description="channel scan, emitter inventory and HTML report (see the header)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("record")
    r.add_argument("config")
    r.add_argument("--channels", help="comma list of 40 MHz primary channels (default: 2.4 GHz and all of 5 GHz)")
    r.add_argument("--dwell", type=float, default=1.5)
    r.add_argument("--cycles", type=int, default=1)
    r.add_argument("--run-id")
    r.add_argument("--out-dir")
    z = sp.add_parser("analyze")
    z.add_argument("run", help="OUT_DIR/RUNID")
    z.add_argument("--geometry")
    z.add_argument("--no-bursts", action="store_true")
    z.add_argument("--delete-raw", action="store_true", help="delete each dwell's IQ once analysed")
    q = sp.add_parser("report", help="rebuild the emitters and the HTML from RUNID.detections.jsonl / .blocks.json")
    q.add_argument("run")
    q.add_argument("--geometry")
    h = sp.add_parser("html")
    h.add_argument("emitters")
    h.add_argument("--out")
    a = ap.parse_args()
    {"record": cmd_record, "analyze": cmd_analyze, "report": cmd_report, "html": cmd_html}[a.cmd](a)


if __name__ == "__main__":
    main()
