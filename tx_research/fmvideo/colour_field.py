#!/usr/bin/env python3
"""NTSC colour field for fwvid --vid-bin with the line-to-line subcarrier flip: every line is two pixel
runs [A 77: front porch 20, sync 24, back porch + burst 33][B 236: picture] = 313 samples, 63.2765 us on the
chip (measured), 226.5 subcarrier cycles. 240 picture lines, each its own buffer (its own sign); A shared
(2 variants). 262 equal lines, progressive. Levels as fpv_sim (sync -40, setup 7.5, white 100, burst 20 IRE)."""
import argparse, sys
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
from vidcomp import Field

ap = argparse.ArgumentParser()
ap.add_argument('--out', required=True)
ap.add_argument('--img')
ap.add_argument('--G', type=float, default=2.0)
ap.add_argument('--dev', type=float, default=2.5, help='sync tip to white, MHz')
ap.add_argument('--tline', type=float, default=63.2765)
ap.add_argument('--cyc', type=float, default=226.5)
ap.add_argument('--width', type=int, default=236)
ap.add_argument('--lines', type=int, default=240)
ap.add_argument('--uvlp', type=float, default=0, help='U/V low-pass (MHz, 0 = none)')
a = ap.parse_args()

TS, FU = 0.2e-6, 5e6
H = a.lines
W = a.width
NA = 313 - (20 + W)                          # A: front porch + sync 24 + breezeway 3 (shared); B: burst 12, porch 8, picture W
FP = NA - 27
fsc = a.cyc / (a.tline * 1e-6)
if a.img:
    img = np.asarray(Image.open(a.img).convert('RGB').resize((W, H), Image.LANCZOS), np.float32) / 255
else:
    img = np.zeros((H, W, 3), np.float32)
    bars = np.array([[1, 1, 1], [1, 1, 0], [0, 1, 1], [0, 1, 0], [1, 0, 1], [1, 0, 0], [0, 0, 1]], np.float32) * .75
    xs = np.linspace(0, 7, W, endpoint=False).astype(int)
    img[:120] = bars[xs]
    rev = np.array([6, -1, 4, -1, 2, -1, 0])[xs]
    img[120:136] = np.where(rev[:, None] >= 0, bars[np.maximum(rev, 0)], 0)
    img[136:172] = np.linspace(0, 1, W)[:, None]
    blocks = np.array([[.8, .1, .1], [.1, .7, .1], [.1, .2, .8], [.9, .6, .4]], np.float32)
    img[172:] = blocks[np.linspace(0, 4, W, endpoint=False).astype(int)]
    im = Image.fromarray((img * 255).astype(np.uint8)); d = ImageDraw.Draw(im)
    d.rectangle([50, 196, 186, 222], fill=(0, 0, 0)); d.text((62, 204), '8812BU  COLOUR', fill=(255, 255, 255))
    img = np.asarray(im, np.float32) / 255
Image.fromarray((img * 255).astype(np.uint8)).save(a.out + '.card.png')

k = a.dev * 1e6 / 140.0
def step(ire):
    return np.clip(np.round((np.asarray(ire, float) - 30.0) * k * 256 / FU), -127, 127).astype(np.int8)

# sample n of a line (0..312), time from the line's sync leading edge: t = (n - (313 - 20 - a.width - 27)) * TS
n = np.arange(313)
t = (n - (313 - 20 - a.width - 27)) * TS
def wline(l):                                   # subcarrier phase, continuous: 226.5 cycles per line
    return 2 * np.pi * fsc * t + np.pi * (l % 2)
def lp(x, mhz):
    if not mhz: return x
    m = np.arange(-8, 9); h = np.sinc(2 * mhz * 1e6 * TS * m) * np.hamming(17); h /= h.sum()
    return np.convolve(np.pad(x, 8, mode='edge'), h, 'valid')
def line(l, kind, rgb=None):
    v = np.zeros(313)
    if kind == 'eq':
        for c in (FP, FP + 156): v[c:(c + 12)] = -40
    elif kind == 'broad':
        for c in (FP, (FP + 156)): v[c:min(c + 135, 313)] = -40
    else:
        v[FP:FP + 24] = -40
        w = wline(l)
        bw = (n >= NA) & (n < NA + 12)
        v[bw] = a.G * 20 * -np.sin(w[bw])
        if kind == 'pic':
            y = rgb @ np.array([.299, .587, .114], np.float32)
            u, vv = lp(.492 * (rgb[:, 2] - y), a.uvlp), lp(.877 * (rgb[:, 0] - y), a.uvlp)
            P0 = NA + 20
            wa = w[P0:P0 + W]
            v[P0:P0 + W] = 7.5 + 92.5 * (y + a.G * (u * np.sin(wa) + vv * np.cos(wa)))
    st = step(v)
    return [('p', st[:NA]), ('p', st[NA:])]
F = Field()
for l in range(1, 263):
    if l <= 3 or 7 <= l <= 9: F.add(line(l, 'eq'))
    elif l <= 6: F.add(line(l, 'broad'))
    elif l < 22 or l >= 22 + H: F.add(line(l, 'blank'))
    else: F.add(line(l, 'pic', img[l - 22]))
info = F.build(a.out + '.vidb')
print(dict(info, fsc_hz=round(fsc, 1)))
