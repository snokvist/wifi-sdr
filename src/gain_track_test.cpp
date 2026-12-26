// SPDX-License-Identifier: GPL-2.0-only
#include "gain_track.h"

#include <cstdio>

int main() {
  int bad = 0;
  const auto is = [&](const char *what, double got, double want) {
    if (got != want)
      bad++, std::printf("FAIL %s: %g, not %g\n", what, got, want);
  };
  wsdr::GainTrack g;
  g.start(30);
  is("before any change", g.of(0, 100), 30);
  g.change(250, 290, 20);
  is("ends where it begins", g.of(150, 250), 30);
  is("over its begin", g.of(200, 251), -1);
  is("inside", g.of(260, 280), -1);
  is("before it has settled", g.of(289, 389), -1);
  is("from where it has", g.of(290, 390), 20);
  g.change(500, 540, 10);
  g.change(520, 600, 5); // told before the one before had settled
  is("between two", g.of(400, 500), 20);
  is("the second begins", g.of(545, 555), -1);
  is("the second settled", g.of(600, 700), 5);
  g.change(800, 810, 7);
  g.change(900, 910, 8);
  is("a bank over two", g.of(790, 950), -1);
  is("a bank after both, none between", g.of(950, 960), 8);
  g.change(1000, 1010, 9);
  g.start(12);
  is("a new stream", g.of(0, 5000), 12);
  std::printf(bad ? "%d failed\n" : "ok\n", bad);
  return bad != 0;
}
