// SPDX-License-Identifier: GPL-2.0-only
#include "txshape.h"

#include <algorithm>
#include <cmath>

namespace wsdr {

namespace {

double bessel_i0(double x) {
  double sum = 1, term = 1;
  for (int k = 1; k < 40; k++)
    sum += term *= x * x / (4.0 * k * k);
  return sum;
}

int16_t to_s16(float v) { // (a NaN becomes 0)
  return static_cast<int16_t>(std::lrint(v >= 1 ? 32767.f : v <= -1 ? -32767.f : v == v ? v * 32767.f : 0.f));
}

} // namespace

void TxShaper::put(float i, float q, std::vector<int16_t> &out) {
  i *= _level;
  q *= _level;
  _clipped += std::abs(i) > 1 || std::abs(q) > 1;
  out.push_back(to_s16(i));
  out.push_back(to_s16(q));
}

void TxShaper::configure(double rate, double top, double level, bool exact) {
  _level = static_cast<float>(level);
  // The simplest up / down that ends within 7 % below top, or the nearest there is
  _up = _down = 1;
  bool met = false;
  for (size_t down = 1; exact && top > 0 && !met && down <= 200; down++) {
    const double up = std::round(top * static_cast<double>(down) / rate);
    if (up >= static_cast<double>(down) && up <= 200 && std::abs(rate * up / static_cast<double>(down) - top) < 1e-7 * top) {
      _up = static_cast<size_t>(up);
      _down = down;
      met = true;
    }
  }
  for (size_t down = 1; !met && top > 0 && down <= 20 && rate * static_cast<double>(_up) / static_cast<double>(_down) < 0.93 * top; down++) {
    const auto up = static_cast<size_t>(top * static_cast<double>(down) / rate);
    if (up * _down > _up * down) {
      _up = up;
      _down = down;
    }
  }
  _rate = rate * static_cast<double>(_up) / static_cast<double>(_down);
  if (converts())
    _rate = std::min(_rate, top); // (the rounding)
  _clipped = 0;
  _taps.clear();
  if (converts()) {
    // Low pass, cut at half of rate (6 dB; flat to 0.42 of it), that also undoes the roll-off of held samples, sin x / x
    // at the new rate. Kaiser window. t in input samples; f in cycles an input sample
    const size_t n = 2 * kReach;
    _taps.resize(_up * n);
    constexpr int kSteps = 1000;
    for (size_t p = 0; p < _up; p++)
      for (size_t j = 0; j < n; j++) {
        const double t = static_cast<double>(p) / static_cast<double>(_up) + static_cast<double>(kReach) - 1 - static_cast<double>(j);
        const double w = t / static_cast<double>(kReach);
        double h = 0;
        for (int k = 0; k < kSteps; k++) {
          const double f = 0.5 * (k + 0.5) / kSteps, a = M_PI * f * static_cast<double>(_down) / static_cast<double>(_up);
          h += a / std::sin(a) * std::cos(2 * M_PI * f * t);
        }
        _taps[p * n + j] = static_cast<float>(h / kSteps * bessel_i0(6 * std::sqrt(std::max(0.0, 1 - w * w))) / bessel_i0(6));
      }
  }
  reset();
}

void TxShaper::reset() {
  _x.assign(converts() ? 2 * kReach : 0, 0.f); // (nothing came before)
  _at = converts() ? kReach * _up : 0;
}

void TxShaper::push(const float *iq, size_t n, bool last, std::vector<int16_t> &out) {
  if (!converts()) {
    for (size_t i = 0; i < n; i++)
      put(iq[2 * i], iq[2 * i + 1], out);
    return;
  }
  const size_t had = _x.size();
  _x.resize(had + 2 * n + (last ? 2 * kReach : 0), 0.f);
  for (size_t i = 0; i < 2 * n; i++) // (a NaN would spread over the filter's length)
    _x[had + i] = iq[i] == iq[i] ? iq[i] : 0.f;
  const size_t have = _x.size() / 2, end = (have - kReach) * _up; // outputs before end have all they need
  for (; _at < end; _at += _down) {
    const float *h = &_taps[_at % _up * 2 * kReach], *x = &_x[2 * (_at / _up - (kReach - 1))];
    float a = 0, b = 0;
    for (size_t j = 0; j < 2 * kReach; j++) {
      a += h[j] * x[2 * j];
      b += h[j] * x[2 * j + 1];
    }
    put(a, b, out);
  }
  if (last) {
    reset();
    return;
  }
  const size_t drop = std::min(have, _at / _up - kReach);
  _x.erase(_x.begin(), _x.begin() + static_cast<std::ptrdiff_t>(2 * drop));
  _at -= drop * _up;
}

} // namespace wsdr
