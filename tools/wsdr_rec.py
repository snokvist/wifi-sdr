# SPDX-License-Identifier: GPL-2.0-only
# Reader for wsdr_probe stream recordings (README "Recording format"): version 1 (PREFIX.json +
# PREFIX.cs16 [+ PREFIX-b.cs16]) and version 2 (adds PREFIX.banks and the identity/clock keys, and
# --raw's PREFIX.u64).
#
#   rec = Recording("captures/x")
#   a, b = rec.iq(0, n)            # complex64 paths A and B from sample 0 (b None if not recorded)
#   rec.chip_us(sample_index)       # chip clock (REG 0x568, us, unwrapped) at that sample
#   rec.host_ns(sample_index)       # host CLOCK_MONOTONIC at that sample (fit, see host_fit)
import json, os
import numpy as np

BANK_DTYPE = np.dtype([("seq", "<u8"), ("host_ns", "<i8"), ("due5", "<u4"), ("start5", "<u4"),
                       ("end5", "<u4"), ("igi", "<i2"), ("stale", "u1"), ("pad", "u1")])


def _sx12(v):
    v = (v & 0xFFF).astype(np.int32)
    return np.where(v & 0x800, v - 0x1000, v)


class Recording:
    def __init__(self, prefix):
        self.prefix = prefix
        with open(prefix + ".json") as f:
            self.meta = json.load(f)
        m = self.meta
        self.version = m.get("format_version", 1)
        self.fs = float(m["sample_rate"])
        self.raw = m.get("format") == "u64"
        self.bank_samples = int(m.get("bank_samples", 8192))
        d = os.path.dirname(prefix)
        files = m.get("files", {})
        self.iq_path = os.path.join(d, files["iq"]) if files.get("iq") else prefix + (".u64" if self.raw else ".cs16")
        bp = os.path.join(d, files["b"]) if files.get("b") else prefix + "-b.cs16"
        self.b_path = None if self.raw else (bp if os.path.exists(bp) else None)
        self.has_b = self.raw and m.get("dma") in (4, 5) or self.b_path is not None
        banks = prefix + ".banks"
        self.banks = np.fromfile(banks, dtype=BANK_DTYPE) if os.path.exists(banks) else None
        # the samples on disk (a recording kept for its timing only may have no IQ file)
        self.n = (os.path.getsize(self.iq_path) // (8 if self.raw else 4) if os.path.exists(self.iq_path)
                  else (len(self.banks) * self.bank_samples if self.banks is not None else 0))
        self._fit = None

    @property
    def station(self):
        return self.meta.get("station", "")

    @property
    def adapter(self):
        return self.meta.get("adapter", {}).get("mac", "")

    @property
    def centre_hz(self):
        if "centre_hz" in self.meta:
            return float(self.meta["centre_hz"])
        ch = int(self.meta["channel"])  # version 1: 40 MS/s recordings ran at 40 MHz width
        f = 2484e6 if ch == 14 else (2407 + 5 * ch) * 1e6 if ch < 14 else (5000 + 5 * ch) * 1e6
        return f + (10e6 if self.fs == 40e6 else 0)

    def iq(self, start=0, count=None):
        """Paths A and B (complex64, 12-bit units) for samples [start, start + count)."""
        count = self.n - start if count is None else min(count, self.n - start)
        if self.raw:
            w = np.memmap(self.iq_path, dtype="<u8", mode="r", offset=8 * start, shape=(count,))
            w = np.asarray(w)
            a = (_sx12(w) + 1j * _sx12(w >> np.uint64(12))).astype(np.complex64)
            b = (_sx12(w >> np.uint64(24)) + 1j * _sx12(w >> np.uint64(36))).astype(np.complex64) if self.has_b else None
            return a, b
        def load(p):
            r = np.memmap(p, dtype="<i2", mode="r", offset=4 * start, shape=(count, 2))
            return ((r[:, 0] + 1j * r[:, 1]) / 16).astype(np.complex64)
        return load(self.iq_path), (load(self.b_path) if self.b_path else None)

    # --- time ------------------------------------------------------------------------------------
    def _bank_of(self, sample):
        """Row in .banks of the bank holding file sample index `sample` (banks are written whole)."""
        return np.asarray(sample) // self.bank_samples

    def bank_first_chip_us(self):
        """Chip time (us, unwrapped from the 2^32 fifths-of-a-us counter) of each written bank's
        first sample: due5 - period5 - guard5."""
        b = self.banks
        due = _unwrap_u32(b["due5"])
        return (due - int(self.meta["period5"]) - int(self.meta["guard5"])) / 5.0

    def chip_us(self, sample):
        r = self._bank_of(sample)
        return self.bank_first_chip_us()[r] + (np.asarray(sample) % self.bank_samples) / self.fs * 1e6

    def host_fit(self):
        """Host CLOCK_MONOTONIC (ns) as a line in chip time, fitted to the lower envelope of the
        trailer arrival times against the chip time the trailer was shipped (end5): an arrival is
        never earlier than that plus the fixed part of the USB latency, which stays in the offset.
        Returns (offset_ns, slope ns/us, arrival latency above the envelope p50/p99 ns)."""
        if self._fit is None:
            b = self.banks
            d = (b["end5"].astype(np.int64) - b["due5"].astype(np.int64)) % (1 << 32)
            d = np.where(d >= 1 << 31, d - (1 << 32), d)
            t = self.bank_first_chip_us() + (d + int(self.meta["period5"]) + int(self.meta["guard5"])) / 5.0
            h = self.banks["host_ns"].astype(np.float64)
            # least squares, then refit to the points within 50 us of the lowest residuals (twice)
            A = np.vstack([np.ones_like(t), t]).T
            keep = np.ones(len(t), bool)
            for _ in range(3):
                c, *_ = np.linalg.lstsq(A[keep], h[keep], rcond=None)
                r = h - A @ c
                keep = r < np.percentile(r, 5) + 50e3
            r = h - A @ c
            c[0] += r.min()
            r -= r.min()
            self._fit = (c[0], c[1], np.percentile(r, 50), np.percentile(r, 99))
        return self._fit

    def host_ns(self, sample):
        off, slope, *_ = self.host_fit()
        return off + slope * self.chip_us(sample)

    def wall_ns(self, sample):
        """CLOCK_REALTIME estimate: host monotonic mapped through the start-of-run clock pair."""
        cs = self.meta["clock_sync"]
        mono = (cs["mono_ns_before"] + cs["mono_ns_after"]) / 2
        return self.host_ns(sample) - mono + cs["realtime_ns"]


def _unwrap_u32(v):
    v = v.astype(np.int64)
    d = np.diff(v)
    d = np.where(d < -(1 << 31), d + (1 << 32), d)
    return np.concatenate([[v[0]], v[0] + np.cumsum(d)]) if len(v) else v
