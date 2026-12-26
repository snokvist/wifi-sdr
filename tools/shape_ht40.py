#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Hide a narrow signal in the payload of one Wi-Fi packet, so that an RTL8812BU sends an approximation of it.

Usage: tools/shape_ht40.py SIGNAL.cf32 RATE OUT.rec [--offset -11.5] [--width 4.8] [--seed 71]     needs numpy and scipy; sends nothing
       tools/shape_ht40.py --self-test

SIGNAL: complex float32 at RATE samples/s, centred on 0 Hz, up to about 3.4 ms (calculated; 0.44 ms were tried on air), --width MHz wide. It comes out --offset MHz beside the centre
of a 40 MHz packet (HT, MCS7: 64-QAM 5/6, convolutional code, short guard interval), from 3.6 us after the packet's data begin.
Several OUT.rec one after the other make a series of packets. To send them, with devourer's txdemo (this TRANSMITS, 40 MHz wide):
  DEVOURER_PID=0xb812 DEVOURER_CHANNEL=149 DEVOURER_HOP_BW=40 DEVOURER_HOP_OFFSET=1 DEVOURER_TX_RATE=MCS7/40/SGI DEVOURER_TX_PWR=0 \\
  DEVOURER_TX_GAP_US=10000 DEVOURER_TX_STDIN=1 DEVOURER_TX_STDIN_MAX=65000 timeout 25 txdemo < OUT.rec          (centre 5755 MHz)

Between 7.8 and 16.6 MHz from the centre, on either side, no pilot tone and no gap disturbs the signal: up to 8 MHz fit there, best around 12.
Silence inside the signal: the band stays only about 11 dB below the signal there, and the figure printed is for the whole length.

What to expect (evidence/shaped-tx/): a 4.1 MHz wide OFDM signal arrives with an SNR of 9.5 dB, which is the method's own limit: enough for QPSK 1/2. About
7 % of the packet's power is in it, the rest beside it. A signal that is Wi-Fi at 5 or 10 MHz needs none of this: DEVOURER_NB_BW=5 sends it as it is.

How: the chip makes 3.6 us symbols of 108 carriers with 8 levels an axis. For the carriers in and near the wanted band the points are chosen, last symbol
first, so that their sum follows the signal (a QR decomposition with quantised back substitution). The code is linear, so the payload bits that put
those points on the air come from a set of equations over GF(2); all other bits are random. The idea is AVATAR-OPENRF's and devourer's tools/precoder."""
import argparse
import struct
import sys
import zlib

import numpy as np
from scipy.linalg import solve_triangular
from scipy.signal import resample_poly

FFT, GUARD = 128, 16  # samples at 40 MS/s
SYM = FFT + GUARD
PILOTS = (-53, -25, -11, 11, 25, 53)  # fixed by the standard: at 3.4, 7.8 and 16.6 MHz
CARRIERS = np.array([c for c in range(-58, 59) if abs(c) > 1 and c not in PILOTS])
CODED, DATA = 648, 540  # bits a symbol
LEVELS = np.array([-7, -5, -1, -3, 7, 5, 1, 3]) / np.sqrt(42)  # by three bits, first one highest
AMP = 1 / np.sqrt(114)  # of a carrier with power 1, for a packet with power 1
HEADER = 24  # bytes txdemo puts in front; they and the sequence number the chip writes there lie in the first symbol


def scrambler(seed, n):
    s, out = seed, np.empty(n, np.uint8)
    for i in range(n):
        out[i] = bit = (s >> 6 ^ s >> 3) & 1
        s = (s << 1 | bit) & 127
    return out


def code_matrix():
    """The coded bits of a symbol, carrier by carrier, from the 6 bits before it and its 540 data bits (GF(2))"""
    k = np.arange(CODED)
    i = 36 * (k % 18) + k // 18
    place = 3 * (i // 3) + (i + CODED - 18 * i // CODED) % 3
    m, k = np.zeros((CODED, DATA + 6), np.uint8), 0
    for n in range(DATA):
        for delays, sent in (((0, 2, 3, 5, 6), (1, 1, 0, 1, 0)), ((0, 1, 2, 3, 6), (1, 0, 1, 0, 1))):
            if sent[n % 5]:
                m[place[k], [n + 6 - d for d in delays]] ^= 1
                k += 1
    return m


CODE = code_matrix()


def modulate(scrambled):
    """What the chip makes of whole symbols of scrambled bits: 40 MS/s, power 1"""
    count = len(scrambled) // DATA
    bits = np.r_[np.zeros(6, np.uint8), scrambled]
    f = np.zeros((count, FFT), complex)
    polarity = 1 - 2.0 * np.resize(scrambler(127, 127), count + 3)
    for n in range(count):
        c = (CODE @ bits[n * DATA:(n + 1) * DATA + 6] & 1).reshape(108, 6)
        f[n, CARRIERS % FFT] = LEVELS[c[:, 0] * 4 + c[:, 1] * 2 + c[:, 2]] + 1j * LEVELS[c[:, 3] * 4 + c[:, 4] * 2 + c[:, 5]]
        for m, pilot in enumerate(PILOTS):
            f[n, pilot % FFT] = polarity[n + 3] * (1, 1, 1, -1, -1, 1)[(n + m) % 6]
    f[:, 1:FFT // 2] *= 1j
    x = np.fft.ifft(f, axis=1) * FFT * AMP
    return np.concatenate([x[:, -GUARD:], x], 1).ravel()


def packet_wave(payload, seed=71, header=bytes(HEADER)):
    """The data part of the packet for this payload, as the chip sends it"""
    mpdu = header + payload
    mpdu += zlib.crc32(mpdu).to_bytes(4, "little")
    end = 16 + 8 * len(mpdu)
    bits = np.zeros(-(-(end + 6) // DATA) * DATA, np.uint8)
    bits[16:end] = np.unpackbits(np.frombuffer(mpdu, np.uint8), bitorder="little")
    bits ^= scrambler(seed, len(bits))
    bits[end:end + 6] = 0
    return modulate(bits)


class Shaper:
    LAGS = 10  # symbols that count in each other's sum

    def __init__(self, offset=-11.5, width=4.8, seed=71, beside=11, level=0.5, ridge=0.02):
        """beside: carriers used beyond the band on each side; level: the signal's power, 1 = all the carriers in the band could give on average"""
        self.offset, self.seed, self.level = offset, seed, level
        # Not carrier -58: one of its bits and one of -51's hang on the same data bit alone, so the two can't be chosen freely
        self.used = [c for c in CARRIERS if c != -58 and abs(c - offset / 0.3125) <= width / 0.625 + beside]
        if not self.used:
            raise ValueError("no carriers there")
        rows = np.concatenate([np.arange(6) + 6 * int(np.flatnonzero(CARRIERS == c)[0]) for c in self.used])
        self._equations(rows)
        t, c = np.arange(-GUARD, FFT), np.array(self.used)
        self.wave = np.exp(2j * np.pi * np.outer(t, c) / FFT) * np.where(c > 0, 1j, 1) * AMP
        # How much of symbol k's carriers is seen in symbol k + j's, in the band only
        span = 32 * SYM
        f = np.fft.fftfreq(span, 1 / 40)
        f = f[abs(f - offset) < width / 2]
        seen = np.exp(-2j * np.pi * np.outer(f, np.arange(SYM)) / 40) @ self.wave
        n, size = len(c), 26
        gram = np.zeros((size * n, size * n), complex)
        for a in range(size):
            for b in range(max(0, a - self.LAGS), min(size, a + self.LAGS + 1)):
                part = seen.conj().T @ (seen * np.exp(-2j * np.pi * f * (b - a) * SYM / 40)[:, None]) / span
                gram[a * n:(a + 1) * n, b * n:(b + 1) * n] = part * (1 - abs(b - a) / (self.LAGS + 1))
        r = np.linalg.cholesky(gram + ridge * np.mean(np.diag(gram).real) * np.eye(size * n)).conj().T
        a = size - self.LAGS - 2  # far enough from both ends: the same for every symbol
        self.r = [r[a * n:(a + 1) * n, (a + j) * n:(a + j + 1) * n] for j in range(self.LAGS + 1)]
        self.power = AMP**2 * sum(abs(k * 0.3125 - offset) < width / 2 for k in self.used)

    def _equations(self, rows):
        a, r, self.pivots = np.concatenate([CODE[rows][:, 6:], np.eye(len(rows), dtype=np.uint8)], 1), 0, []
        for c in range(DATA):
            p = np.flatnonzero(a[r:, c])
            if len(p):
                a[[r, r + p[0]]] = a[[r + p[0], r]]
                others = np.flatnonzero(a[:, c])
                a[others[others != r]] ^= a[r]
                self.pivots.append(c)
                r += 1
                if r == len(rows):
                    break
        if r < len(rows):
            raise ValueError("the code can't put the wanted points on all these carriers: another offset, or a narrower signal")
        self.rows, self.solution = rows, a[:, DATA:]

    def _points(self, y):
        """Level numbers (0..7, lowest to highest) of the used carriers, symbols x carriers x 2, whose sum follows y"""
        b, r, n = y @ self.wave.conj(), self.r, len(self.used)
        z = np.zeros_like(b)
        for k in range(len(b)):
            z[k] = solve_triangular(r[0], b[k] - sum(r[j].conj().T @ z[k - j] for j in range(1, min(self.LAGS, k) + 1)), trans="C")
        x, out = np.zeros_like(b), np.zeros((len(b), n, 2), int)
        for k in range(len(b) - 1, -1, -1):
            v = z[k] - sum(r[j] @ x[k + j] for j in range(1, min(self.LAGS, len(b) - 1 - k) + 1))
            for i in range(n - 1, -1, -1):
                u = (v[i] - r[0][i, i + 1:] @ x[k, i + 1:]) / r[0][i, i].real
                out[k, i] = [min(max(round((w * np.sqrt(42) + 7) / 2), 0), 7) for w in (u.real, u.imag)]
                x[k, i] = complex(*(2 * out[k, i] - 7)) / np.sqrt(42)
        return out

    def payload(self, signal, rng=None):
        """signal: 40 MS/s, centred on 0 Hz -> the packet's payload, without the header and the checksum"""
        rng = rng or np.random.default_rng()
        count = -(-len(signal) // SYM)
        if (count + 2) * DATA // 8 > 65000:  # what the usage line lets txdemo take
            raise ValueError("signal too long for one packet")
        y = np.zeros(count * SYM, complex)
        y[:len(signal)] = signal
        y *= np.exp(2j * np.pi * self.offset / 40 * (np.arange(len(y)) + SYM))
        y *= np.sqrt(self.level * self.power / np.mean(abs(signal[abs(signal) > 0]) ** 2))
        gray = np.argsort(np.argsort(LEVELS).argsort())  # level number -> its three bits
        total = count + 2  # the header's symbol before, the checksum's after
        scramble = scrambler(self.seed, total * DATA)
        bits = rng.integers(0, 2, total * DATA).astype(np.uint8)
        for k, points in enumerate(self._points(y.reshape(count, SYM)), 1):
            g = gray[points]
            want = (np.stack([g >> 2, g >> 1, g], -1) & 1).ravel()
            here = slice(k * DATA, (k + 1) * DATA)
            wrong = want ^ (CODE[self.rows] @ bits[k * DATA - 6:(k + 1) * DATA] & 1)
            fix = np.zeros(DATA, np.uint8)
            fix[self.pivots] = self.solution @ wrong.astype(np.uint8) & 1
            bits[here] ^= fix
        octets = (total * DATA - 22) // 8
        return np.packbits((bits ^ scramble)[16:16 + 8 * octets], bitorder="little").tobytes()[HEADER:-4]


def snr(wave, signal, offset, width):
    """How well the band of a packet follows the signal, dB"""
    n = len(signal)
    z = wave[SYM:SYM + n] * np.exp(-2j * np.pi * offset / 40 * (np.arange(n) + SYM))
    band = abs(np.fft.fftfreq(n, 1 / 40)) < width / 2
    a, b = np.fft.fft(signal)[band], np.fft.fft(z)[band]
    g = np.vdot(a, b) / np.vdot(a, a)
    return 10 * np.log10(np.sum(abs(g * a) ** 2) / np.sum(abs(b - g * a) ** 2))


def noise(n, width, rng):
    f = np.fft.fft(rng.normal(size=n) + 1j * rng.normal(size=n))
    f[abs(np.fft.fftfreq(n, 1 / 40)) >= width / 2] = 0
    return np.fft.ifft(f)


def self_test():
    assert "".join(map(str, scrambler(127, 16))) == "0000111011110010"  # IEEE 802.11, 17.3.5.5
    assert abs(np.mean(abs(modulate(np.random.default_rng(1).integers(0, 2, DATA * 40).astype(np.uint8))) ** 2) - 1) < 0.05
    ok = True
    for offset, width, least in ((-11.5, 4.2, 10), (12.0, 4.2, 10), (6.0, 4.2, 3), (-12.2, 7.4, 8), (12.2, 7.4, 8), (-13.0, 4.2, 10)):  # (a pilot lies in the third)
        rng = np.random.default_rng(2)
        signal = noise(12000, width, rng)
        payload = Shaper(offset, width + 0.6).payload(signal, rng)
        other = bytes(range(HEADER))  # the header must not matter
        good, bad = snr(packet_wave(payload, 71, other), signal, offset, width), snr(packet_wave(payload, 72), signal, offset, width)
        ok &= good > least and bad < 0
        print(f"{offset:+.1f} MHz, {width} MHz wide: {len(payload)} bytes, {good:.1f} dB; with another scrambler start {bad:.1f} dB")
    print("ok" if ok else "FAILED")
    return not ok


def main():
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("signal")
    ap.add_argument("rate", type=float)
    ap.add_argument("out")
    ap.add_argument("--offset", type=float, default=-11.5, help="MHz from the packet's centre")
    ap.add_argument("--width", type=float, default=4.8, help="MHz; a little more than the signal has")
    ap.add_argument("--seed", type=int, default=71, help="the chip's scrambler start value")
    a = ap.parse_args()
    if not 0 < a.rate <= 200e6 or a.rate % 1000:
        ap.error("RATE: up to 200e6 samples/s, in whole thousands")
    if not 1 <= a.seed <= 127:
        ap.error("--seed: 1 to 127")
    if not 0 < a.width <= 20 or abs(a.offset) + a.width / 2 > 18.1:
        ap.error("the signal has to lie within 18.1 MHz of the packet's centre")
    if any(abs(c * 0.3125 - a.offset) < a.width / 2 for c in (*PILOTS, 0)):
        print("a pilot tone or the centre lies in the signal: it will be worse. Best: --offset -12 or 12", file=sys.stderr)
    x = np.fromfile(a.signal, np.complex64).astype(complex)
    if not len(x) or not np.isfinite(x).all() or not x.any():
        ap.error("SIGNAL: empty, all zero, or not only numbers")
    d = np.gcd(40_000_000, int(a.rate))
    x = resample_poly(x, 40_000_000 // d, int(a.rate) // d, window=("kaiser", 8.0))
    try:
        payload = Shaper(a.offset, a.width, a.seed).payload(x)
    except ValueError as e:
        ap.error(str(e))
    quality = snr(packet_wave(payload, a.seed), x, a.offset, a.width)
    with open(a.out, "wb") as f:
        f.write(struct.pack("<I", len(payload)) + payload)
    print(f"{len(payload)} bytes; in the band the packet follows the signal with {quality:.1f} dB (calculated)")


if __name__ == "__main__":
    main()
