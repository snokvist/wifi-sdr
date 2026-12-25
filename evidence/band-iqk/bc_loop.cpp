// Throwaway: one bring-up, then alternate between two channels in different bands; per leg the CRC-good frames,
// the strongest beaconing AP's RSSI/SNR/EVM, and, with DUMP_DIR set, a BB/RF register dump of every leg.
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include <libusb.h>
#include "RxPacket.h"
#include "SelectedChannel.h"
#include "UsbOpen.h"
#include "WiFiDriver.h"
#include "env_config.h"
#include "logger.h"
using namespace std::chrono_literals;
static std::atomic<uint64_t> g_ok{0}; static std::atomic<bool> g_on{false};
struct B { double r[2], s[2], e[2]; };
static std::mutex mu; static std::map<std::array<uint8_t,6>, std::vector<B>> g;
static uint32_t rd(libusb_device_handle *h, uint16_t a) { uint8_t b[4]={}; for (int i=0;i<3;i++) if (libusb_control_transfer(h,0xc0,5,a,0,b,4,500)==4) return b[0]|b[1]<<8|b[2]<<16|(uint32_t)b[3]<<24; return 0xffffffff; }
int main(int c, char **v) {
  const int a = atoi(v[1]), b = atoi(v[2]), n = atoi(v[3]);
  auto log = std::make_shared<Logger>(); libusb_context *ctx; if (libusb_init(&ctx)<0) return 1;
  auto *h = libusb_open_device_with_vid_pid(ctx, 0x0bda, 0xb812); if (!h) { puts("open failed"); return 1; }
  std::shared_ptr<devourer::UsbDeviceLock> lock;
  if (devourer::claim_interface_then_reset(h, devourer::find_wifi_interface(h), log, true, lock, {}, ctx)) return 1;
  WiFiDriver w(log); auto dev = w.CreateRadio(h, ctx, lock, devourer_config_from_env()); if (!dev) return 1;
  auto cb = [](const Packet &p) { if (p.RxAtrib.crc_err) return; g_ok++; if (g_on && p.Data.size()>=16 && p.Data[0]==0x80) {
    std::array<uint8_t,6> sa; memcpy(sa.data(), p.Data.data()+10, 6); std::lock_guard<std::mutex> l(mu);
    g[sa].push_back({{(double)p.RxAtrib.rssi[0],(double)p.RxAtrib.rssi[1]},{(double)p.RxAtrib.snr[0],(double)p.RxAtrib.snr[1]},{(double)p.RxAtrib.evm[0],(double)p.RxAtrib.evm[1]}}); } };
  auto sc = [](int ch){ return SelectedChannel{(uint8_t)ch,0,CHANNEL_WIDTH_20}; };
  std::atomic<bool> done{false}; std::thread rx([&]{ dev->Init(cb, sc(a)); done = true; });
  for (int i=0;i<300 && !g_ok && !done;i++) std::this_thread::sleep_for(100ms);
  std::this_thread::sleep_for(2s);
  const char *dd = getenv("DUMP_DIR");
  for (int k=0;k<=n && !done;k++) {
    const int ch = k%2 ? b : a; if (k) dev->SetMonitorChannel(sc(ch));
    std::this_thread::sleep_for(300ms); { std::lock_guard<std::mutex> l(mu); g.clear(); } g_ok=0; g_on=true;
    std::this_thread::sleep_for(2s); g_on=false; const uint64_t f=g_ok;
    std::vector<B> best; std::array<uint8_t,6> who{}; { std::lock_guard<std::mutex> l(mu); double top=-1; for (auto &[sa,x]:g) { if (x.size()<8) continue; double m=0; for (auto&q:x) m+=q.r[0]; m/=x.size(); if (m>top) {top=m; best=x; who=sa;} } }
    B t{}; for (auto &q:best) for (int i=0;i<2;i++) { t.r[i]+=q.r[i]/best.size(); t.s[i]+=q.s[i]/best.size(); t.e[i]+=q.e[i]/best.size(); }
    printf("leg %d ch %d%s frames/s %.0f ap ..%02x n %zu rssi %.1f/%.1f snr %.1f/%.1f evm %.1f/%.1f 808=%08x 838=%08x 9a4=%08x cbc=%08x%s\n", k, ch, k?"":" (bring-up)", f/2.0, who[5], best.size(), t.r[0],t.r[1],t.s[0],t.s[1],t.e[0],t.e[1], rd(h,0x808), rd(h,0x838), rd(h,0x9a4), rd(h,0xcbc), f==0?" DEAF":""); fflush(stdout);
    if (dd) { std::string p=std::string(dd)+"/leg"+std::to_string(k)+"-ch"+std::to_string(ch)+(f?"":"-deaf")+".txt"; FILE *o=fopen(p.c_str(),"w");
      for (uint32_t r=0x0;r<0x800;r+=4) fprintf(o,"mac %04x %08x\n",r,rd(h,r)); for (uint32_t r=0x800;r<0x1d00;r+=4) fprintf(o,"bb %04x %08x\n",r,rd(h,r));
      for (uint32_t r=0;r<0x400;r+=4) fprintf(o,"rfA %02x %05x\nrfB %02x %05x\n",r/4,rd(h,0x2800+r)&0xfffff,r/4,rd(h,0x2c00+r)&0xfffff); fclose(o); }
  }
  while (!done) { dev->StopRxLoop(); std::this_thread::sleep_for(100ms); } rx.join(); dev->Stop(); dev.reset();
  libusb_release_interface(h, 0); libusb_close(h); lock.reset(); libusb_exit(ctx); return 0;
}
