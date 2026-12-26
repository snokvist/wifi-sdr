// SPDX-License-Identifier: GPL-2.0-only
// Halving the sample rate, once or several times, of frames of L int16 lanes (I, Q of one chain or of two). Half-band filters: a short
// one for every halving but the last, whose band is far from the edge; a steep one for the last.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
namespace wsdr {
// A 14-bit value as a bank's 12-bit field; a filter's overshoot stays at full scale
inline uint64_t to_iq12(int16_t v) { return static_cast<uint64_t>(static_cast<uint32_t>(std::clamp((v + 2) >> 2, -2048, 2047)) & 0xfffu); }

// Input of 14 bits, sign extended (what the cards give): more would overflow the sum of two samples
template <int L> class Halver {
 public:
  // pairs: of taps either side of the centre, an even number; beta: Kaiser
  Halver(int pairs, double beta) : _n(pairs) {
    const auto i0 = [](double x) { double s = 1, t = 1; for (int k = 1; k < 40; k++) s += t *= x * x / (4.0 * k * k); return s; };
    double sum = 0; std::vector<double> h(pairs);
    for (int j = 0; j < pairs; j++) { const double k = 2 * j + 1, r = k / (2.0 * pairs); h[j] = std::sin(M_PI * k / 2) / (M_PI * k) * i0(beta * std::sqrt(1 - r * r)) / i0(beta); sum += 2 * h[j]; }
    for (int j = 0; j < pairs; j++) _h.push_back(static_cast<int16_t>(std::lrint(h[j] * 0.5 / sum * 32768)));
    reset();
  }
  void reset() { _e.assign(static_cast<size_t>(_n) * L, 0); _o.assign(static_cast<size_t>(2 * _n - 1) * L, 0); }
  // n frames, even; n / 2 come out
  void push(const int16_t *x, size_t n, std::vector<int16_t> &out) {
    const size_t m = n / 2, he = _e.size(), ho = _o.size(), at = out.size();
    _e.resize(he + m * L); _o.resize(ho + m * L); out.resize(at + m * L);
    int16_t *e = _e.data() + he, *o = _o.data() + ho;
    for (size_t i = 0; i < m; i++) { std::memcpy(e + i * L, x + 2 * i * L, 2 * L); std::memcpy(o + i * L, x + (2 * i + 1) * L, 2 * L); }
    const size_t all = m * L; size_t s = 0; int16_t *y = out.data() + at;
    const int16_t *c = _e.data() + L, *p = _o.data(); // the centre tap's frame; the oldest odd one
#if defined(__SSE2__)
    // 8 lanes at a time, two pairs of taps in one multiply-add
    const __m128i half = _mm_set1_epi16(1 << 14), one = _mm_set1_epi16(1);
    const auto at16 = [](const int16_t *q) { return _mm_loadu_si128(reinterpret_cast<const __m128i *>(q)); };
    for (; s + 8 <= all; s += 8) {
      const __m128i mid = at16(c + s), hc = _mm_unpacklo_epi16(half, one), r = _mm_set1_epi16(1 << 14);
      __m128i lo = _mm_madd_epi16(_mm_unpacklo_epi16(mid, r), hc), hi = _mm_madd_epi16(_mm_unpackhi_epi16(mid, r), hc);
      for (int j = 0; j < _n; j += 2) {
        const auto k = static_cast<size_t>(j);
        const __m128i u = _mm_add_epi16(at16(p + s + (_n - 1 - k) * L), at16(p + s + (_n + k) * L)), v = _mm_add_epi16(at16(p + s + (_n - 2 - k) * L), at16(p + s + (_n + 1 + k) * L));
        const __m128i h = _mm_set1_epi32(static_cast<int32_t>(static_cast<uint32_t>(static_cast<uint16_t>(_h[k])) | static_cast<uint32_t>(static_cast<uint16_t>(_h[k + 1])) << 16));
        lo = _mm_add_epi32(lo, _mm_madd_epi16(_mm_unpacklo_epi16(u, v), h));
        hi = _mm_add_epi32(hi, _mm_madd_epi16(_mm_unpackhi_epi16(u, v), h));
      }
      _mm_storeu_si128(reinterpret_cast<__m128i *>(y + s), _mm_packs_epi32(_mm_srai_epi32(lo, 15), _mm_srai_epi32(hi, 15)));
    }
#endif
    for (; s < all; s++) {
      int32_t v = (static_cast<int32_t>(c[s]) << 14) + (1 << 14);
      for (int j = 0; j < _n; j++) v += (p[s + static_cast<size_t>(_n - 1 - j) * L] + p[s + static_cast<size_t>(_n + j) * L]) * _h[static_cast<size_t>(j)];
      y[s] = static_cast<int16_t>(std::clamp(v >> 15, -32768, 32767));
    }
    std::memmove(_e.data(), _e.data() + m * L, he * 2); _e.resize(he); std::memmove(_o.data(), _o.data() + m * L, ho * 2); _o.resize(ho);
  }
 private:
  int _n; std::vector<int16_t> _h, _e, _o;
};

// The rate halved N times (0: none), for the MediaTek cards: flat to 0.003 dB up to 0.40 of the new rate, from 0.60 on at least 70 dB down
// (halve_test); in between lies the last filter's slope, whose upper half folds in.
template <int L> class Decimator {
 public:
  static constexpr size_t kLanes = L;
  static constexpr int kLast = 16, kBefore = 6; // pairs of taps
  explicit Decimator(int halvings) {
    for (int i = 0; i < halvings; i++)
      _h.push_back(i == halvings - 1 ? Halver<L>(kLast, 6.5) : Halver<L>(kBefore, 7.0));
    _t.resize(_h.size());
  }
  size_t factor() const { return size_t{1} << _h.size(); }
  // How many input frames an output frame lies behind the newest frame that went in for it
  double delay() const {
    double d = 0;
    for (size_t i = 0; i < _h.size(); i++) // (a filter's centre: its pairs less one, in its own output frames; the newest of two is the odd one)
      d += (2.0 * ((i + 1 == _h.size() ? kLast : kBefore) - 1) + 1) * static_cast<double>(size_t{1} << i);
    return d;
  }
  // The first output frames after the start, still short of input
  static constexpr size_t kStart = 2 * kLast + 2 * kBefore;
  // n frames, a multiple of factor(): n / factor() come out, valid until the next call
  const std::vector<int16_t> &push(const int16_t *x, size_t n) {
    for (size_t i = 0; i < _h.size(); i++) {
      _t[i].clear();
      _h[i].push(x, n, _t[i]);
      x = _t[i].data();
      n /= 2;
    }
    return _t.back();
  }

 private:
  std::vector<Halver<L>> _h;
  std::vector<std::vector<int16_t>> _t;
};
} // namespace wsdr
