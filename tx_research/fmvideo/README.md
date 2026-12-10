# FM analog video from the RTL8812BU (8822B): B/W and colour NTSC

Untracked research notes and tools, 2026-12-10. Radiated bench: ch 161 only, bursts of 10 s or less, TX gain 0,
TX 8812BU 8-1, RX 8812BU 2-1, about 1 m apart.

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

## Limits
- **Grain:** thermal FM noise at about 12 dB CNR. More TX power is the lever; not tried, under the gain-0 rule.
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
