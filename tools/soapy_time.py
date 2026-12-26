#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the time stamps of the SoapySDR "wsdr" module (receive only): every read must carry one, the samples between two reads must fill the
time between their stamps, a retune must show as a jump forward, and none may lie in the future.
Usage: SOAPY_SDR_PLUGIN_PATH=build-soapy tools/soapy_time.py [--args driver=wsdr,pid=0xb812,bus=2] [--rate 10e6] [--freq 5180e6] [--seconds 4] [--channels 0,1]
"""
import argparse
import sys
import time

import numpy as np
import SoapySDR
from SoapySDR import SOAPY_SDR_CS16, SOAPY_SDR_HAS_TIME, SOAPY_SDR_OVERFLOW, SOAPY_SDR_RX

ap = argparse.ArgumentParser()
ap.add_argument("--args", default="driver=wsdr")
ap.add_argument("--rate", type=float, default=10e6)
ap.add_argument("--freq", type=float, default=5180e6)
ap.add_argument("--seconds", type=float, default=4)
ap.add_argument("--channels", default="0")
ap.add_argument("--read", type=int, default=30000)  # not a multiple of a bank (8192), so stamps inside banks are used too
a = ap.parse_args()
ch = [int(c) for c in a.channels.split(",")]
dev = SoapySDR.Device(a.args)
dev.setSampleRate(SOAPY_SDR_RX, 0, a.rate)
dev.setFrequency(SOAPY_SDR_RX, 0, a.freq)
dev.setGain(SOAPY_SDR_RX, 0, 20)
fs = dev.getSampleRate(SOAPY_SDR_RX, 0)
off = time.time() - dev.getHardwareTime() / 1e9
print(f"{fs / 1e6} MS/s; getHardwareTime: {dev.hasHardwareTime()}, {off * 1e6:.0f} us from the system clock")
st = dev.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CS16, ch)
dev.activateStream(st)
buf = [np.empty(2 * a.read, np.int16) for _ in ch]
got, over, bare, moved = [], 0, 0, None
t0 = time.time()
while time.time() - t0 < a.seconds:
    if moved is None and time.time() - t0 > a.seconds / 2:
        dev.setFrequency(SOAPY_SDR_RX, 0, a.freq + 20e6)
        moved = time.time()
    r = dev.readStream(st, buf, a.read, timeoutUs=500000)
    now = time.time()
    if r.ret > 0:
        bare += not r.flags & SOAPY_SDR_HAS_TIME
        got.append((r.timeNs / 1e9, r.ret, now, over))
    elif r.ret == SOAPY_SDR_OVERFLOW:
        over += 1
dev.deactivateStream(st)
dev.closeStream(st)
g = np.array(got)
err = np.diff(g[:, 0]) - g[:-1, 1] / fs  # what is between a read's end and the next one's stamp
same = np.diff(g[:, 3]) == 0  # (an overflow in between: samples are missing)
jump = np.flatnonzero(err > 1e-3)
settled = np.arange(len(err)) > 20
steady = np.abs(err[(err <= 1e-3) & settled])
age = g[:, 2] - (g[:, 0] + g[:, 1] / fs)
print(f"{len(g)} reads, {bare} without a stamp, {over} overflows; between stamps: median {np.median(steady) * 1e6:.2f} us off, largest {steady.max() * 1e6:.1f} us")
print("jumps:", [(round(g[i + 1, 0] - g[0, 0], 3), f"{err[i] * 1e3:.1f} ms") for i in jump], f"retuned at {moved - g[0, 0]:.3f} s; backwards: {int((np.diff(g[:, 0]) < 0).sum())}")
print(f"a read's end lay {age.min() * 1e6:.0f} us (least) to {np.median(age) * 1e6:.0f} us (median) before it was handed out")
unexplained = [i for i in jump if same[i] and not (g[i + 1, 0] > moved - 0.05 and g[i, 0] < moved + 1)]
ok = not bare and len(g) > 10 and steady.max() < 2e-4 and age.min() > -2e-5 and not unexplained and any(g[i + 1, 0] > moved - 0.05 for i in jump) and abs(off) < 1e-3
print("ok" if ok else "NOT OK")
sys.exit(not ok)
