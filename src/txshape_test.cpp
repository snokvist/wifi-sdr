// SPDX-License-Identifier: GPL-2.0-only
// Offline checks of TxShaper. Exit 0 = all pass.   txshape_test RATE TOP LEVEL < cf32 > s16: only convert, to compare with others
#include "txshape.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <limits>

using namespace wsdr;

int main(int argc, char **argv) {
  if (argc == 4) {
    TxShaper s;
    s.configure(std::atof(argv[1]), std::atof(argv[2]), std::atof(argv[3]));
    std::vector<float> in(1 << 20);
    std::vector<int16_t> out;
    for (size_t n; (n = std::fread(in.data(), 8, in.size() / 2, stdin)) > 0;)
      s.push(in.data(), n, false, out);
    s.push(nullptr, 0, true, out);
    std::fwrite(out.data(), 2, out.size(), stdout);
    std::fprintf(stderr, "%.0f\n", s.rate());
    return 0;
  }
  int bad = 0;
  const auto check = [&](bool ok, const char *what, double v) {
    std::printf("%s  %s (%.4g)\n", ok ? "ok  " : "FAIL", what, v);
    bad += !ok;
  };
  for (const double rate : {50e3, 1e6, 2.5e6, 3e6, 5e6, 5.85e6, 7.53e6}) {
    TxShaper s;
    s.configure(rate, 7.53e6, 0.5);
    std::printf("%.0f S/s to %.0f\n", rate, s.rate());
    check(s.rate() <= 7.53e6 + 1e-3 && (s.rate() >= 0.93 * 7.53e6 || !s.converts()), "the rate that comes out", s.rate());
    const size_t n = 20000;
    std::vector<float> x(2 * n);
    for (const double f : {-0.4, 0.05, 0.3}) { // of rate
      for (size_t i = 0; i < n; i++) {
        x[2 * i] = 0.8f * static_cast<float>(std::cos(2 * M_PI * f * static_cast<double>(i)));
        x[2 * i + 1] = 0.8f * static_cast<float>(std::sin(2 * M_PI * f * static_cast<double>(i)));
      }
      std::vector<int16_t> one, many;
      s.push(x.data(), n, true, one);
      for (size_t k = 0, m = 1; k < n; k += m, m = m * 5 % 1777 + 1) {
        m = std::min(m, n - k);
        const size_t before = many.size() / 2;
        s.push(&x[2 * k], m, k + m == n, many);
        if (many.size() / 2 - before > s.most(m))
          check(false, "no more samples than most()", static_cast<double>(many.size() / 2 - before));
      }
      check(one == many, "in one piece as in many", static_cast<double>(one.size()));
      // the tone's level, with what holding a sample takes away, and all the rest
      const double r = s.rate(), g = f * rate / r;
      const auto a = static_cast<size_t>(40 * r / rate), z = one.size() / 2 - a;
      std::complex<double> t = 0;
      double p = 0;
      for (size_t i = a; i < z; i++) {
        const std::complex<double> v(one[2 * i], one[2 * i + 1]);
        t += v * std::polar(1.0, -2 * M_PI * g * static_cast<double>(i));
        p += std::norm(v);
      }
      t /= static_cast<double>(z - a);
      p /= static_cast<double>(z - a);
      const double held = s.converts() ? std::sin(M_PI * g) / (M_PI * g) : 1;
      check(std::abs(std::abs(t) * held / (0.4 * 32767) - 1) < 0.005, "level", std::abs(t) * held / (0.4 * 32767));
      check(std::abs(std::arg(t)) < 0.01, "in time", std::arg(t));
      check(10 * std::log10((p - std::norm(t)) / std::norm(t) + 1e-12) < -55, "everything else, dB", 10 * std::log10((p - std::norm(t)) / std::norm(t) + 1e-12));
    }
    x[100] = std::numeric_limits<float>::quiet_NaN();
    std::vector<int16_t> out;
    s.push(x.data(), 1000, true, out);
    check(out.size() / 2 >= static_cast<size_t>(1000 * s.rate() / rate) && out.size() / 2 <= static_cast<size_t>(1000 * s.rate() / rate) + 1, "as long as the input, with a NaN", static_cast<double>(out.size() / 2));
  }
  TxShaper s;
  s.configure(2510000.0 / 3, 7.53e6, 1);
  check(s.rate() <= 7.53e6, "never above the highest rate", s.rate() - 7.53e6);
  std::vector<float> x(4000);
  std::vector<int16_t> out;
  for (size_t i = 0; i < x.size() / 2; i++)
    x[2 * i] = static_cast<float>(std::cos(0.8 * M_PI * static_cast<double>(i))), x[2 * i + 1] = static_cast<float>(std::sin(0.8 * M_PI * static_cast<double>(i)));
  s.configure(7.1e6, 7.53e6, 1);
  s.push(x.data(), x.size() / 2, true, out);
  check(s.clipped() == 0 && !s.converts(), "full scale as it is: nothing cut", static_cast<double>(s.clipped()));
  out.clear();
  s.configure(5e6, 7.53e6, 1);
  s.push(x.data(), x.size() / 2, true, out);
  check(s.clipped() > out.size() / 8, "full scale converted: cut samples are counted", static_cast<double>(s.clipped()));
  out.clear();
  s.configure(5e6, 7.53e6, 0.7);
  s.push(x.data(), x.size() / 2, true, out);
  check(s.clipped() == 0, "3 dB lower: nothing cut", static_cast<double>(s.clipped()));
  // The MT7921 is clean at whole multiples of 8 processor cycles only: exactly there, or as without
  for (const double rate : {1e6, 2e6, 2.5e6, 4e6, 5e6, 4.9e6}) {
    s.configure(rate, 16e6 / 3, 1, true);
    check(std::abs(s.rate() - 16e6 / 3) < 0.01 && s.converts(), "exact: 5.3333 MS/s from", rate);
  }
  s.configure(16e6 / 3, 16e6 / 3, 1, true);
  check(!s.converts(), "exact: already there, left alone", s.rate());
  s.configure(3.95e6, 3.2e6, 1, true);
  check(!s.converts() && s.rate() == 3.95e6, "exact: never down", s.rate());
  s.configure(1234567, 16e6 / 3, 1, true);
  check(s.converts() && s.rate() <= 16e6 / 3 && s.rate() > 0.9 * 16e6 / 3, "exact: no such ratio, near it", s.rate());
  std::puts(bad ? "FAIL" : "all pass");
  return bad != 0;
}
