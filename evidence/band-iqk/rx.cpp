// 8812CU: count the tagged frames of tx.cpp per case and rate, with RSSI/SNR/EVM means of path A
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <mutex>
#include <set>
#include <thread>
#include <libusb.h>
#include "RxPacket.h"
#include "SelectedChannel.h"
#include "UsbOpen.h"
#include "WiFiDriver.h"
#include "env_config.h"
#include "logger.h"
struct A { int n = 0, bad = 0; double r = 0, s = 0, e = 0; };
int main(int, char **v) {
  const int ch = atoi(v[1]), sec = atoi(v[2]); std::mutex mu; std::map<std::pair<int, int>, A> g; std::atomic<int> all{0};
  auto log = std::make_shared<Logger>(); libusb_context *ctx; libusb_init(&ctx);
  auto *h = libusb_open_device_with_vid_pid(ctx, 0x0bda, 0xc812); if (!h) { puts("open failed"); return 1; }
  std::shared_ptr<devourer::UsbDeviceLock> lock;
  if (devourer::claim_interface_then_reset(h, devourer::find_wifi_interface(h), log, true, lock, {}, ctx)) return 1;
  { WiFiDriver w(log); auto dev = w.CreateRadio(h, ctx, lock, devourer_config_from_env()); if (!dev) return 1;
    std::atomic<bool> done{false};
    std::thread t([&] { dev->Init([&](const Packet &p) { all++; auto &d = p.Data; if (d.size() < 25 || d[10] != 2 || d[11] != 0x57 || d[12] != 0x53 || d[13] != 0x44 || d[14] != 0x52) return;
      std::lock_guard<std::mutex> l(mu); auto &x = g[{d[15], d[24]}]; if (p.RxAtrib.crc_err) { x.bad++; return; } x.n++; x.r += p.RxAtrib.rssi[0]; x.s += p.RxAtrib.snr[0]; x.e += p.RxAtrib.evm[0]; }, SelectedChannel{(uint8_t)ch, 0, CHANNEL_WIDTH_20}); done = true; });
    for (int i = 0; i < 100 && !all && !done; i++) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    puts("READY"); fflush(stdout); FILE *stop = nullptr; for (int i = 0; i < sec * 10 && !(stop = fopen(v[3], "r")); i++) std::this_thread::sleep_for(std::chrono::milliseconds(100)); if (stop) fclose(stop);
    while (!done) { dev->StopRxLoop(); std::this_thread::sleep_for(std::chrono::milliseconds(100)); } t.join(); dev->Stop(); }
  const char *rn[3] = {"6M", "MCS4", "MCS7"}; printf("frames of anybody: %d\n", (int)all);
  for (auto &[k, x] : g) if (k.second < 3) printf("tag %2d %-4s good %4d bad %3d rssi %.1f snr %.1f evm %.1f\n", k.first, rn[k.second], x.n, x.bad, x.n ? x.r / x.n : 0, x.n ? x.s / x.n : 0, x.n ? x.e / x.n : 0);
  libusb_release_interface(h, 0); libusb_close(h); lock.reset(); libusb_exit(ctx); return 0;
}
