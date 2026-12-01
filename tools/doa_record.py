#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# doa_record.py — record one direction-finding station: every 8812BU in the station config at once.
#
#   sudo tools/doa_record.py station.toml [--run-id ID] [--seconds S] [--dry-run]
#
# 1. Finds each configured adapter by its efuse MAC: the plugged-in Realtek/alias devices from sysfs,
#    their MACs from the cache tools/host_check.sh --ident keeps (valid while bus, port and devnum
#    are unchanged), else `wsdr_probe ident` on it (~5 s each).
# 2. Raises usbfs_memory_mb (until reboot) when N adapters need more than it allows: each 40 MS/s
#    stream posts 256 x 16 KiB bulk-IN transfers. The old value is restored at the end.
# 3. Starts one `wsdr_probe stream` per adapter, pinned (its USB thread and its writer each to their own
#    core unless the config says), all told to start streaming at the same CLOCK_MONOTONIC instant
#    (--start-at; the bring-ups run in parallel before it).
# 4. Writes OUT_DIR/RUNID.manifest.json: the station, the config, the host (host_check), and per
#    adapter its MAC, label, port, files, CPUs, exit code and the recorder's summary line.
import argparse, datetime, glob, json, os, shutil, subprocess, sys, time, tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
KNOWN = {"0bda:b812": 0xb812, "2357:0138": 0xb812, "2357:0115": 0xb812, "2357:012d": 0xb812}
USBFS = "/sys/module/usbcore/parameters/usbfs_memory_mb"


def sysfs_adapters():
    out = []
    for u in glob.glob("/sys/bus/usb/devices/*"):
        try:
            uid = open(u + "/idVendor").read().strip() + ":" + open(u + "/idProduct").read().strip()
        except OSError:
            continue
        if uid in KNOWN:
            dev = os.path.basename(u)
            out.append({"usb_id": uid, "pid": KNOWN[uid], "bus": int(open(u + "/busnum").read()),
                        "port": dev.split("-", 1)[1], "devnum": int(open(u + "/devnum").read()),
                        "speed_mbps": int(open(u + "/speed").read())})
    return out


def cache_path():
    home = os.path.expanduser("~" + os.environ.get("SUDO_USER", "")) if os.environ.get("SUDO_USER") else os.path.expanduser("~")
    return os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.join(home, ".cache")), "wsdr", "units.tsv")


def identify(adapters, probe):
    cache = {}
    cp = cache_path()
    if os.path.exists(cp):
        for line in open(cp):
            k, *v = line.split()
            if v:
                cache[k] = v[0]
    for a in adapters:
        key = f"{a['bus']}-{a['port']}-{a['devnum']}"
        if key in cache:
            a["mac"] = cache[key]
            continue
        r = subprocess.run([probe, "ident", "--pid", hex(a["pid"]), "--bus", str(a["bus"]), "--port", a["port"]],
                           capture_output=True, text=True, timeout=60)
        for line in r.stdout.splitlines():
            if '"ident"' in line:
                a["mac"] = json.loads(line)["adapter"]["mac"]
        if a.get("mac"):
            os.makedirs(os.path.dirname(cp), exist_ok=True)
            with open(cp, "a") as f:
                f.write(f"{key}\t{a['mac']}\n")
    return adapters


def main():
    ap = argparse.ArgumentParser(description="record every adapter of a DoA station together (see the header)")
    ap.add_argument("config")
    ap.add_argument("--run-id")
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--dry-run", action="store_true", help="print the plan, record nothing")
    a = ap.parse_args()
    cfg = tomllib.load(open(a.config, "rb"))
    st, cap = cfg.get("station", {}), cfg.get("capture", {})
    probe = cap.get("probe", "build/wsdr_probe")
    probe = probe if os.path.isabs(probe) else os.path.join(REPO, probe)
    want = cfg.get("adapter", [])
    if not want:
        raise SystemExit("no [[adapter]] in the config")
    found = identify(sysfs_adapters(), probe)
    by_mac = {x.get("mac", "").lower(): x for x in found}
    missing = [w["mac"] for w in want if w["mac"].lower() not in by_mac]
    if missing:
        raise SystemExit(f"not plugged in (or not identified): {missing}; present: {[x.get('mac') for x in found]}")
    run_id = a.run_id or datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    out_dir = cap.get("out_dir", "/dev/shm/doa")
    os.makedirs(out_dir, exist_ok=True)
    seconds = a.seconds or cap.get("seconds", 10)
    ncpu = os.cpu_count() or 1
    plan = []
    for k, w in enumerate(want):
        x = by_mac[w["mac"].lower()]
        label = w.get("label", w["mac"].replace(":", ""))
        # default pinning: CPU 0 left to the system; adapter k gets 1+2k (USB thread) and 2+2k (writer)
        cpu = w.get("cpu", (1 + 2 * k) % ncpu)
        wcpu = w.get("writer_cpu", (2 + 2 * k) % ncpu)
        prefix = os.path.join(out_dir, f"{run_id}-{label}")
        cmd = [probe, "stream", "--pid", hex(x["pid"]), "--bus", str(x["bus"]), "--port", x["port"],
               "--channel", str(cap.get("channel", 36)), "--bw", str(cap.get("bw", 40)), "--rate", "1",
               "--dfir", str(cap.get("bw", 40)), "--dma", "4", "--path", "ab", "--seconds", str(seconds),
               "--station", st.get("id", ""), "--out", prefix, "--cpu", str(cpu), "--writer-cpu", str(wcpu)]
        if cap.get("raw", True):
            cmd.append("--raw")
        if cap.get("duty"):
            cmd += ["--duty", cap["duty"]]
        if cap.get("skip_iqk"):
            cmd.append("--skip-iqk")
        if "igi" in cap:
            cmd += ["--igi", str(cap["igi"]), "--nocca"]
        if x["speed_mbps"] < 5000:
            print(f"warning: {label} is at {x['speed_mbps']}M; 40 MS/s needs USB 3", file=sys.stderr)
        plan.append({"label": label, "mac": x["mac"], "usb": x, "prefix": prefix, "cpu": cpu, "writer_cpu": wcpu, "cmd": cmd})
    need_mb = 4 * len(plan) + 4
    old_usbfs = int(open(USBFS).read())
    if a.dry_run:
        print(json.dumps({"run_id": run_id, "usbfs_memory_mb": old_usbfs, "needs_mb": need_mb, "plan": plan}, indent=1))
        return
    if os.geteuid() != 0:
        raise SystemExit("run as root (USB access, usbfs_memory_mb)")
    raised = old_usbfs != 0 and old_usbfs < need_mb
    if raised:
        open(USBFS, "w").write(str(2 * need_mb))
        print(f"usbfs_memory_mb {old_usbfs} -> {2 * need_mb} (restored at the end)", file=sys.stderr)
    host = os.path.join(out_dir, f"{run_id}.host.json")
    subprocess.run([os.path.join(HERE, "host_check.sh"), "--json", host], capture_output=True, timeout=60)
    start_at = time.clock_gettime_ns(time.CLOCK_MONOTONIC) + int(cap.get("start_delay_s", 12) * 1e9)
    t_launch = datetime.datetime.now().isoformat(timespec="milliseconds")
    procs = []
    try:
        for p in plan:
            p["cmd"] += ["--start-at", str(start_at)]
            log = open(p["prefix"] + ".log", "w")
            procs.append((p, subprocess.Popen(p["cmd"], stdout=subprocess.PIPE, stderr=log, text=True), log))
        for p, proc, log in procs:
            out, _ = proc.communicate()
            log.close()
            p["rc"] = proc.returncode
            p["summary"] = next((json.loads(l) for l in out.splitlines() if l.startswith('{"ev":"stream"')), None)
            p["ok"] = bool(p["summary"] and p["summary"].get("ok"))
    finally:
        for p, proc, _ in procs:
            if proc.poll() is None:
                proc.terminate()
        if raised:
            open(USBFS, "w").write(str(old_usbfs))
    man = {"format": "wsdr-doa-run", "version": 1, "run_id": run_id, "station": st, "capture": cap,
           "seconds": seconds, "launched": t_launch, "start_at_mono_ns": start_at,
           "usbfs_memory_mb": {"before": old_usbfs, "during": 2 * need_mb if raised else old_usbfs},
           "host": json.load(open(host)) if os.path.exists(host) else None,
           "config_file": os.path.abspath(a.config), "config": cfg,
           "adapters": [{k: v for k, v in p.items() if k != "cmd"} | {"cmd": " ".join(p["cmd"])} for p in plan]}
    mp = os.path.join(out_dir, f"{run_id}.manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f, indent=1)
    shutil.copy(a.config, os.path.join(out_dir, f"{run_id}.station.toml"))
    if os.environ.get("SUDO_UID"):
        for fn in glob.glob(os.path.join(out_dir, run_id + "*")):
            os.chown(fn, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
    ok = all(p.get("ok") for p in plan)
    print(f"{'ok' if ok else 'FAILED'}: {mp}")
    for p in plan:
        s = p.get("summary") or {}
        print(f"  {p['label']} {p['mac']} rc={p.get('rc')} ok={s.get('ok')} stream_s={s.get('stream_s')} end_max_us={s.get('end_max_us')}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
