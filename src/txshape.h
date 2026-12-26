// SPDX-License-Identifier: GPL-2.0-only
// What goes to the transmitter: the level below its lowest power, and any rate brought near the highest one. The card holds each
// sample until the next, so copies of the signal lie at multiples of the sample rate: the higher that is, the further away and
// the weaker they are. The same method as mt-wifi-sdr's tools/sdr_tx.py (Shaper), measured on air there.
#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>

namespace wsdr {

class TxShaper {
 public:
  // rate: of the samples given. top: the highest one the card may get; 0: keep RATE. level: at most 1
  // exact: up to TOP itself if a ratio of numbers up to 200 leads there; else as without. Never down: the filter is one for going up
  void configure(double rate, double top, double level, bool exact = false);
  double rate() const { return _rate; } // of the samples that come out
  bool converts() const { return _up != _down; }
  uint64_t clipped() const { return _clipped; } // samples cut at full scale since configure(): the filter can raise the peaks
  // Interleaved I, Q, full scale 1, n samples; appends int16 I, Q to out. last: nothing follows without a pause, so what the
  // filter still holds (16 samples) comes too, and the next call starts afresh.
  void push(const float *iq, size_t n, bool last, std::vector<int16_t> &out);
  void reset();
  // How many samples come out for n more, at most
  size_t most(size_t n) const { return (n + 2 * kReach) * _up / _down + 2; }

 private:
  static constexpr size_t kReach = 16; // input samples the filter reaches either way
  double _rate = 0;
  float _level = 1;
  uint64_t _clipped = 0;
  void put(float i, float q, std::vector<int16_t> &out);
  size_t _up = 1, _down = 1;
  std::vector<float> _taps; // _up phases of 2 * kReach, each in the order of the input
  std::vector<float> _x;    // input still needed, I, Q
  size_t _at = 0;           // the next output sample's place, in 1 / _up of an input sample from _x[0]
};

} // namespace wsdr
