// SPDX-License-Identifier: GPL-2.0-only
// Which gain a bank of a running stream was taken at, when the card tells where in the stream its gain changed
// (MT7921_SDR_GAIN_AT). Places are bytes since the stream began.
#pragma once
#include <deque>

namespace wsdr {

class GainTrack {
public:
  void start(double db) {
    _db = db;
    _next.clear();
  }
  // The old gain up to `from`, db from `settled` on; in the order they were made
  void change(double from, double settled, double db) { _next.push_back({from, settled, db}); }
  // The gain of [begin, end), -1: it changed in there. Banks in the order of the stream.
  double of(double begin, double end) {
    for (; !_next.empty() && begin >= _next.front().settled; _next.pop_front())
      _db = _next.front().db;
    return !_next.empty() && end > _next.front().from ? -1 : _db;
  }

private:
  struct Change {
    double from, settled, db;
  };
  double _db = -1;
  std::deque<Change> _next;
};

} // namespace wsdr
