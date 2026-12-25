// open on A, (change to B,) send N short frames of each rate at a low flat power, tagged; then stop.
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <vector>
#include <libusb.h>
#include "SelectedChannel.h"
#include "RadiotapBuilder.h"
#include "UsbOpen.h"
#include "WiFiDriver.h"
#include "env_config.h"
#include "logger.h"
#include "IRadio.h"
int main(int, char **v) {
  const int a = atoi(v[1]), b = atoi(v[2]), n = atoi(v[3]), tag = atoi(v[4]), pwr = atoi(v[5]);
  auto log = std::make_shared<Logger>(); libusb_context *ctx; if (libusb_init(&ctx) < 0) return 1;
  auto *h = libusb_open_device_with_vid_pid(ctx, 0x0bda, 0xb812); if (!h) { puts("open failed"); return 1; }
  std::shared_ptr<devourer::UsbDeviceLock> lock;
  if (devourer::claim_interface_then_reset(h, devourer::find_wifi_interface(h), log, true, lock, {}, ctx)) return 1;
  { WiFiDriver w(log); auto dev = w.CreateRadio(h, ctx, lock, devourer_config_from_env()); if (!dev) return 1;
    auto sc = [](int c) { return SelectedChannel{(uint8_t)c, 0, CHANNEL_WIDTH_20}; };
    dev->SetTxPowerIndexOverride(pwr); dev->InitWrite(sc(a)); if (b != a) dev->SetMonitorChannel(sc(b));
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    int sent = 0; const char *rates[3] = {"6M", "MCS4", "MCS7"};
    for (int i = 0; i < n * 3; i++) { auto rt = devourer::build_stream_radiotap(devourer::parse_tx_mode_str(rates[i % 3]));
      std::vector<uint8_t> f(rt.begin(), rt.end()); uint8_t m[24] = {0x08, 0x00, 0, 0, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x02, 0x57, 0x53, 0x44, 0x52, (uint8_t)tag, 0x02, 0x57, 0x53, 0x44, 0x52, (uint8_t)tag, 0, 0};
      f.insert(f.end(), m, m + 24); f.push_back(i % 3); for (int k = 0; k < 199; k++) f.push_back((uint8_t)(k * 37 + i));
      sent += dev->send_packet(f.data(), f.size()); std::this_thread::sleep_for(std::chrono::milliseconds(2)); }
    printf("tag %d open %d send on %d: %d of %d handed over\n", tag, a, b, sent, n * 3); fflush(stdout);
    std::this_thread::sleep_for(std::chrono::milliseconds(200)); dev->Stop(); }
  libusb_release_interface(h, 0); libusb_close(h); lock.reset(); libusb_exit(ctx); return 0;
}
