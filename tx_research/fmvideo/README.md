# FM analog video from the RTL8812BU (8822B): B/W and colour NTSC

Research notes and tools, 2026-12-10. Radiated bench: ch 161 only, bursts of 10 s or less, TX gain 0 (gain 0..31
in the sweep below, with the owner's OK), TX 8812BU 8-1, RX 8812BU 2-1, about 1 m apart.

## How it works
- With LO injection off, the TX output is the LO-leak IDAC vector, RF 0x58 (I [19:14], Q [13:8]). Writes only
  take effect with RF 0xDF[4]=1. Rotating the vector on a circle gives single-sideband FM.
- The WCPU (`src/fw/txvid8822b.S`) plays a run list. Each sample adds a phase step and writes one LSSI word.
  - Run word: [31:23] n, [22] pixel, then [15:0] step (const run) or [21:0] address (pixel run).
- `wsdr_txprobe fwvid --vid-bin F` plays a field composed on the host (`vidcomp.py`, `colour_field.py`).

## Chip timing (measured on hardware)
- **Writes:** 200.0 ns each (5.000 MS/s), the bus write limit. MCUFW_CTRL [13:12]=1 halves the CPU and slows
  writes; 2 or 3 leave the chip unable to boot firmware until [13:12] is cleared (`fix80.cpp`).
- **Run switches:** const→const costs 0. The const→pixel plus pixel→const pair costs 0.3055 µs. Pixel→pixel
  costs 0.3375 µs. The split of the two pixel→pixel switches inside a line varies by about 25 ns between runs,
  so keep the burst and the picture in one pixel run.
- **IMEM:** pixel bytes cost about 25 ns more each, so IMEM can't hold pixels.
- **DMEM:** holds data below 0xC000 only (48 KB; `fb.verify`); addresses wrap at 64 KiB.
- **Host access:** any host DMEM access during play stretches one line by about 1 µs, so nothing is polled now.

## Colour NTSC (`colour_field.py`)
- **Line:** [A: front porch, sync, breezeway (shared)][B: burst 12, porch 8, picture W (one buffer per line)],
  313 writes, 63.2765 µs measured = 226.5 subcarrier cycles. The subcarrier flips 180° each line, fsc
  3.579528 MHz.
- **Field:** 262 equal lines, progressive, 60.32 Hz.
- **Memory:** test cards dedupe to about 6 KB. Pictures fit at 156 px × 230 lines.
- **Decoding:** kepyur and studio report NTSC, colour, about 94 % of lines locked. Hue is right to within about
  4°, repeatable across runs.
- **Chroma gain G:** saturation is ×0.69 at G=1.3, the best compromise. The 1.42 MHz alias, an inherent 5 MS/s
  image of the 3.58 MHz chroma, drives luma past the decoder's clamp at high G (fable-colour-review.md). Below
  G≈0.7 the burst is too noisy at gain 0 and the colour killer turns colour off.
- **Circle centre:** measured null ≈ I 15.0, Q 20.86 (`--lok-i0 15 --lok-q0 20.86`). The residual carrier
  went from −19 dB to below −32 dB against the tone.

## TX gain (RF 0x00[4:0])
The IDAC tone goes through the TX gain chain. `fwlok` tone (312.5 kHz, radius 14), RX 20 MS/s IGI 0x30, 1 m:

| gain | tone over RX floor | TX noise rise near tone (1-4 MHz) | tone minus noise rise |
|---|---|---|---|
| 0  | 42.7 dB | (below the off reference) | - |
| 6  | 51.8 dB | 0 dB | 52 dB |
| 12 | 54.8 dB | 1.8 dB | 53 dB |
| 16 | 57.1 dB | 2.7 dB | 54.4 dB |
| 20 | 60.1 dB | 4.5 dB | 55.6 dB |
| 24 | 61.2 dB | 5.4 dB | 55.8 dB |
| 28 | 62.0 dB | 8.1 dB | 53.9 dB |
| 31 | 62.2 dB | 9.0 dB | 53.2 dB |

Steps come in pairs (2≈4, 6≈8≈10). Above 24 the TX noise floor rises faster than the tone, so **gain 20 is the
sweet spot**: about +10 dB usable SNR over gain 0. RX peak stayed at 15k of 32k counts (no clipping).

Colour bars (`mg*.vidb`), kpcol + huemeas, 4 s each:

| TX gain, G | burst_err | sat | white-bar luma noise | hue |
|---|---|---|---|---|
| 0, 1.3  | 0.25  | ×0.70 | 0.060 | +3.7° |
| 20, 1.3 | 0.145 | ×0.75 | 0.038 | +4.0° |
| 20, 1.0 | 0.21  | ×0.79 | 0.042 | +4.7° |
| 20, 0.7 | 0.38  | ×0.79 | 0.062 | +5.4° |
| 20, 0.5 | 0.39  | ×0.33 | 0.084 | +9.9° |

Lock stays about 94 % (beacon tears and the line rate, not noise). Lower G no longer kills colour at 0.7, but
the decoder scales chroma by the burst, so a weak burst shows as chroma noise: G 1.0-1.3 stays best. Live in
studio at gain 20 the testsrc2 photo held colour for the whole 9 s burst (it flickered at gain 0):
`results/studio-colour-testsrc2-gain20.png`.

## Limits
- **Grain:** thermal FM noise, about 12 dB CNR at gain 0 and about 26 dB wideband at gain 20. Gain 20 cuts the
  picture noise by about 4 dB, less than the ~10 dB tone gain; what limits it now was not isolated.
- **Deviation:** 2.5 MHz sync tip to white against a real VTX's about 8 MHz.
- **Stripes:** the 1.42 MHz alias shows on coloured areas. Only a faster write clock would cure it, and none was
  found.
- **Goggles:** untested.

## Tools
- `vidsim.py`: the chip model.
- `kpcol.cpp`: kepyur offline colour decode; `KPLP_MHZ` sets a channel filter.
- `huemeas.py`: per-bar hue and saturation.
- `colsim.py`: ideal-composite simulation.
- `run_lok.py`: TX plus RX capture.
- `studio_tap.mjs`, `studio_cmd.mjs`: drive a running wsdr-studio.
