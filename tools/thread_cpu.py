#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Per-thread CPU use of a running process, from /proc/PID/task/*/stat (utime + stime), sampled until
# the process exits. Prints one JSON line: per thread name/tid, the mean and peak CPU % (one core =
# 100) over the run, and the CPU it last ran on.
#   tools/thread_cpu.py PID [--interval 1.0] [--out FILE]
import json, os, sys, time

def snap(pid):
    out = {}
    for tid in os.listdir(f"/proc/{pid}/task"):
        try:
            with open(f"/proc/{pid}/task/{tid}/stat") as f:
                s = f.read()
            with open(f"/proc/{pid}/task/{tid}/comm") as f:
                name = f.read().strip()
        except OSError:
            continue
        rest = s[s.rindex(")") + 2:].split()  # fields from 3 (state) on
        ticks = int(rest[11]) + int(rest[12])  # utime, stime (fields 14, 15)
        out[int(tid)] = (name, ticks, int(rest[36]))  # field 39: processor last run on
    return out

def main():
    pid = int(sys.argv[1])
    iv = float(sys.argv[sys.argv.index("--interval") + 1]) if "--interval" in sys.argv else 1.0
    hz = os.sysconf("SC_CLK_TCK")
    first, prev, t_prev = None, None, time.monotonic()
    t0 = t_prev
    peak, names, cpus, last = {}, {}, {}, {}
    while os.path.exists(f"/proc/{pid}"):
        cur = snap(pid)
        now = time.monotonic()
        if first is None:
            first = dict(cur)
        if prev is not None:
            dt = now - t_prev
            for tid, (name, ticks, cpu) in cur.items():
                if tid in prev:
                    pct = 100.0 * (ticks - prev[tid][1]) / hz / dt
                    peak[tid] = max(peak.get(tid, 0.0), pct)
        for tid, (name, ticks, cpu) in cur.items():
            names[tid], cpus[tid], last[tid] = name, cpu, ticks
            first.setdefault(tid, (name, ticks, cpu))
        prev, t_prev = cur, now
        time.sleep(iv)
    span = t_prev - t0
    rows = []
    for tid in sorted(last):
        mean = 100.0 * (last[tid] - first[tid][1]) / hz / span if span > 0 else 0.0
        rows.append({"tid": tid, "name": names[tid], "mean_pct": round(mean, 1),
                     "peak_pct": round(peak.get(tid, 0.0), 1), "last_cpu": cpus[tid]})
    res = {"pid": pid, "seconds": round(span, 1), "threads": rows}
    line = json.dumps(res)
    print(line)
    if "--out" in sys.argv:
        with open(sys.argv[sys.argv.index("--out") + 1], "w") as f:
            f.write(line + "\n")

main()
