// SPDX-License-Identifier: GPL-2.0-only
// Offline checks of Decimator (halve.h). Exit 0 = all pass.
#include "halve.h"

#include <complex>
#include <cstdio>
#include <random>

using namespace wsdr;

namespace {
int bad = 0;
void check(bool ok, const char *what, int factor, double v) {
  std::printf("%s  /%d %s (%.4g)\n", ok ? "ok  " : "FAIL", factor, what, v);
  bad += !ok;
}
// Both chains: a tone at f cycles an input frame, chain 1 upside down
std::vector<int16_t> tone(double f, size_t n, double a = 7000) {
  std::vector<int16_t> x(4 * n);
  for (size_t i = 0; i < n; i++) {
    const double p = 2 * M_PI * f * static_cast<double>(i);
    x[4 * i] = static_cast<int16_t>(std::lrint(a * std::cos(p))), x[4 * i + 1] = static_cast<int16_t>(std::lrint(a * std::sin(p)));
    x[4 * i + 2] = static_cast<int16_t>(-x[4 * i]), x[4 * i + 3] = static_cast<int16_t>(-x[4 * i + 1]);
  }
  return x;
}
double level(double f, int halvings) { // dB, out against in
  const size_t n = 1 << 15;
  Decimator<4> d(halvings);
  const auto x = tone(f, n);
  const auto &y = d.push(x.data(), n);
  double s = 0;
  size_t k = 0;
  for (size_t i = Decimator<4>::kStart; i < y.size() / 4; i++, k++)
    s += y[4 * i] * static_cast<double>(y[4 * i]) + y[4 * i + 1] * static_cast<double>(y[4 * i + 1]);
  return 10 * std::log10(s / static_cast<double>(k) / 49e6 + 1e-12);
}
} // namespace

int main() {
  for (int h = 1; h <= 4; h++) {
    const int q = 1 << h;
    double flat = 0, stop = -200;
    for (double u = -0.4; u <= 0.4001; u += 0.02)
      flat = std::max(flat, std::abs(level(u / q, h)));
    for (double f = 0.6 / q; f < 0.5; f += 0.0037)
      stop = std::max({stop, level(f, h), level(-f, h)});
    check(flat < 0.0035, "flat to 0.40 of the new rate, dB", q, flat);
    check(stop < -70, "from 0.60 of the new rate on, dB", q, stop);

    // The same whatever the pieces
    std::mt19937 r(1);
    std::vector<int16_t> x(4 * 40000), whole, parts;
    for (auto &v : x)
      v = static_cast<int16_t>(static_cast<int>(r() % 16384) - 8192);
    Decimator<4> a(h), b(h);
    whole = a.push(x.data(), 40000);
    for (size_t at = 0; at < 40000;) {
      const size_t n = std::min<size_t>(40000 - at, static_cast<size_t>(q) * (1 + r() % 300));
      const auto &y = b.push(&x[4 * at], n);
      parts.insert(parts.end(), y.begin(), y.end());
      at += n;
    }
    check(whole == parts && whole.size() == 4 * 40000 / static_cast<size_t>(q), "in pieces as in one", q, static_cast<double>(parts.size()));

    // Full scale, square: nothing wraps round
    for (size_t i = 0; i < x.size(); i++)
      x[i] = i / 4 / 97 % 2 ? 8191 : -8192;
    Decimator<4> c(h);
    const auto &s = c.push(x.data(), 40000);
    int most = 0;
    for (const int16_t v : s)
      most = std::max(most, std::abs(static_cast<int>(v)));
    check(most > 8000 && most < 12000, "full scale square: the highest value", q, most);
    int wrong = 0, cut = 0;
    for (const int16_t v : s) {
      const int f = (static_cast<int>(to_iq12(v)) ^ 0x800) - 0x800; // as a reader of the bank takes it
      wrong += std::abs(f * 4 - std::clamp(static_cast<int>(v), -8192, 8188)) > 2;
      cut += v < -8194;
    }
    check(!wrong && cut > 0, "... in 12 bits: overshoot stays at full scale, wrong", q, wrong);

    // delay(): the phase of a slow tone at the last frame out, and the chains stay apart
    const double f = 0.05 / q;
    const size_t n = 8192;
    const auto t = tone(f, n);
    Decimator<4> d(h);
    const auto &y = d.push(t.data(), n);
    const size_t e = y.size() - 4;
    const std::complex<double> got(y[e], y[e + 1]);
    const double at = static_cast<double>(n - 1) - d.delay();
    const double off = std::arg(got * std::polar(1.0, -2 * M_PI * f * at)) / (2 * M_PI * f);
    check(std::abs(off) < 0.05, "delay(): off by, input frames", q, off);
    check(std::abs(y[e] + y[e + 2]) <= 1 && std::abs(y[e + 1] + y[e + 3]) <= 1, "chain 1 is chain 1", q, y[e + 2]);
  }
  std::puts(bad ? "FAIL" : "all pass");
  return bad != 0;
}
