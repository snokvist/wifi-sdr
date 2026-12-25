// nothing sent: firmware hops 1 <-> 36; is the band's IQK result still in place 150 ms after each? And when does RF18 land?
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <thread>
#include <vector>
#include <libusb.h>
#include "SelectedChannel.h"
#include "UsbOpen.h"
#include "WiFiDriver.h"
#include "env_config.h"
#include "logger.h"
using C = std::chrono::steady_clock; static libusb_device_handle *h;
static uint32_t rd(uint16_t a) { uint8_t b[4]={}; for (int i=0;i<3;i++) if (libusb_control_transfer(h,0xc0,5,a,0,b,4,500)==4) return b[0]|b[1]<<8|b[2]<<16|(uint32_t)b[3]<<24; return 0xffffffff; }
static void wr(uint16_t a, uint32_t v) { uint8_t b[4]={(uint8_t)v,(uint8_t)(v>>8),(uint8_t)(v>>16),(uint8_t)(v>>24)}; libusb_control_transfer(h,0x40,5,a,0,b,4,500); }
struct St { std::array<uint32_t,32> f; std::array<uint32_t,6> r; };
static St get() { St s{}; for (int p=0;p<2;p++) for (int x=0;x<2;x++) { wr(0x1b00,0xf8000008u|p<<1); uint32_t o=rd(0x1b0c)&~0x3000u; wr(0x1b0c,o|(x?0x1000:0x3000)); uint32_t d=rd(0x1bd4)&~0x1f0000u; wr(0x1bd4,d|0x100000);
    for (uint32_t i=0;i<8;i++) { wr(0x1bd8,0xe0000001u+i*4); s.f[p*16+x*8+i]=rd(0x1bfc)&0x0fff0fff; } wr(0x1bd8,0); wr(0x1b0c,o); }
  s.r={rd(0x2960)&0xfffff,rd(0x2d60)&0xfffff,rd(0x0c94)&0xc01,rd(0x0e94)&0xc01,rd(0x2b7c)&0xfffff,rd(0x2f7c)&0xfffff}; return s; }
int main(int c, char **v) { const int n=atoi(v[1]), gap=c>2?atoi(v[2]):150;
  auto log=std::make_shared<Logger>(); libusb_context *ctx; if (libusb_init(&ctx)<0) return 1; h=libusb_open_device_with_vid_pid(ctx,0x0bda,0xb812); if (!h) { puts("open failed"); return 1; }
  std::shared_ptr<devourer::UsbDeviceLock> lock; if (devourer::claim_interface_then_reset(h,devourer::find_wifi_interface(h),log,true,lock,{},ctx)) return 1;
  { WiFiDriver w(log); auto cfg=devourer_config_from_env(); cfg.tuning.thermal_track=false; auto dev=w.CreateRadio(h,ctx,lock,cfg); if (!dev) return 1;
    auto sc=[](int k){ return SelectedChannel{(uint8_t)k,0,CHANNEL_WIDTH_20}; }; std::map<int,St> want; dev->InitWrite(sc(36)); want[36]=get(); dev->FastRetune(1,true); std::this_thread::sleep_for(std::chrono::milliseconds(150)); want[1]=get();
    printf("filters differ between bands: %d\n", want[1].f!=want[36].f); std::vector<double> land; int fb=0, rb[6]={}; int late=0;
    for (int i=0;i<n;i++) { const int ch=i%2?1:36; auto t0=C::now(); dev->FastRetune(ch,true); const double ret=std::chrono::duration<double,std::milli>(C::now()-t0).count(); double ms=0;
      while ((rd(0x2860)&0xff)!=(uint32_t)ch) { ms=std::chrono::duration<double,std::milli>(C::now()-t0).count(); if (ms>400) break; std::this_thread::sleep_for(std::chrono::microseconds(300)); }
      if (ms>ret) late++; land.push_back(ms); std::this_thread::sleep_for(std::chrono::milliseconds(gap)); St g=get(); const St &x=want[ch]; if (g.f!=x.f) { fb++; int d=0; for (int k=0;k<32;k++) d+=g.f[k]!=x.f[k]; printf("hop %d to %d: %d filter words differ (landed %.1f ms)\n", i, ch, d, ms); }
      for (int k=0;k<4;k++) if (g.r[k]!=x.r[k]) { rb[k]++; if (rb[k]<4) printf("hop %d to %d: reg %d is %x, was %x (landed %.1f ms)\n", i, ch, k, g.r[k], x.r[k], ms); } }
    std::sort(land.begin(),land.end()); printf("%d hops: filters wrong %d | RF58 A %d B %d | c94 %d e94 %d | landed after the return %d, max %.1f ms\n", n, fb, rb[0], rb[1], rb[2], rb[3], late, land.back()); dev->Stop(); }
  libusb_release_interface(h,0); libusb_close(h); lock.reset(); libusb_exit(ctx); return 0; }
