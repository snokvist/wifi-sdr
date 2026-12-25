// no frames sent: InitWrite on the first channel, SetMonitorChannel through the rest, dump MAC/BB/RF
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <libusb.h>
#include "SelectedChannel.h"
#include "UsbOpen.h"
#include "WiFiDriver.h"
#include "env_config.h"
#include "logger.h"
static uint32_t rd(libusb_device_handle *h, uint16_t a) { uint8_t b[4]={}; for (int i=0;i<3;i++) if (libusb_control_transfer(h,0xc0,5,a,0,b,4,500)==4) return b[0]|b[1]<<8|b[2]<<16|(uint32_t)b[3]<<24; return 0xffffffff; }
int main(int c, char **v) {
  auto log = std::make_shared<Logger>(); libusb_context *ctx; if (libusb_init(&ctx)<0) return 1;
  auto *h = libusb_open_device_with_vid_pid(ctx, 0x0bda, 0xb812); if (!h) { puts("open failed"); return 1; }
  std::shared_ptr<devourer::UsbDeviceLock> lock;
  if (devourer::claim_interface_then_reset(h, devourer::find_wifi_interface(h), log, true, lock, {}, ctx)) return 1;
  { WiFiDriver w(log); auto dev = w.CreateRadio(h, ctx, lock, devourer_config_from_env()); if (!dev) return 1;
    auto sc = [](int k){ return SelectedChannel{(uint8_t)k,0,CHANNEL_WIDTH_20}; };
    dev->SetTxPowerIndexOverride(16); dev->InitWrite(sc(atoi(v[2]))); for (int i=3;i<c;i++) dev->SetMonitorChannel(sc(atoi(v[i])));
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    FILE *o=fopen(v[1],"w"); for (uint32_t r=0;r<0x800;r+=4) fprintf(o,"mac %04x %08x\n",r,rd(h,r)); for (uint32_t r=0x800;r<0x2000;r+=4) fprintf(o,"bb %04x %08x\n",r,rd(h,r));
    for (uint32_t r=0;r<0x400;r+=4) fprintf(o,"rfA %02x %05x\nrfB %02x %05x\n",r/4,rd(h,0x2800+r)&0xfffff,r/4,rd(h,0x2c00+r)&0xfffff); fclose(o); dev->Stop(); }
  libusb_release_interface(h,0); libusb_close(h); lock.reset(); libusb_exit(ctx); return 0;
}
