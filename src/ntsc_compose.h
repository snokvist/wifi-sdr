// SPDX-License-Identifier: GPL-2.0-only
// NTSC colour fields for VideoTx (vtx.h): RGB24 pictures -> the run list and DMEM image that
// txvid8822b.S plays, and the per-frame picture bytes a moving picture rewrites. A port of
// tx_research/fmvideo/colour_field.py + vidcomp.py (same bytes; the measurements behind the constants are in
// tx_research/fmvideo/README.md).
//
// Line: 313 writes = 63.2765 us on the chip = 226.5 subcarrier cycles, so the subcarrier flips 180 deg from
// line to line. [A: front porch, sync 24, breezeway 3; shared][B: burst 12, porch 8, picture width; one
// buffer per picture line]. Burst and picture share B because the time between two pixel runs jitters.
// Field: 262 equal lines, progressive, 60.32 Hz, played from line 10 (after vertical sync) so a frame copy
// replaces the 18 blank lines there; the picture follows. Lines l and l+2 have the same subcarrier
// phase, so they share one buffer (a full-width picture then fits the 48 KB of DMEM).
// Levels: sync -40, setup 7.5, white 100, burst 20 IRE (x G); 30 IRE = 0 Hz; sync tip to white = 2.5 MHz.
#pragma once

#include <cstdint>
#include <vector>

#include "vtx.h"

namespace wsdr {

class NtscComposer {
public:
  // The picture: the whole active line (258 samples, 8-sample front porch) by 230 lines, lines l and l+2
  // sharing a buffer (32 KB of DMEM), after an 18-line copy slot (~1.1 ms for 32 KB). These are tied together
  // by DMEM size and copy time, so they are constants.
  static constexpr int kWidth = 258, kLines = 230;
  // G: chroma and burst gain (1.3: the best saturation against the 1.42 MHz alias; README).
  explicit NtscComposer(double G = 1.3);
  // rgb: RGB24, kWidth x kLines, row-major.
  VtxField field(const uint8_t *rgb) const;              // the field, showing rgb
  std::vector<uint8_t> frame(const uint8_t *rgb) const;  // VtxField::pic_len bytes: rgb as a frame update
  std::vector<uint8_t> test_card() const;                // RGB24 colour bars, reverse bars, ramp, blocks

private:
  double _G;
  double _sin[2][313], _cos[2][313]; // subcarrier per line parity and sample
  std::vector<int8_t> line_steps(int l, int kind, const float *rgb_row) const; // 313 steps
};

} // namespace wsdr
