// LD_PRELOAD: copies what is written to /dev/mt7921_sdr to $TAP.iq, and logs the ioctls that matter to $TAP.log
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static FILE *iq, *lg;
static int is_card(int fd) { char p[32], b[64]; snprintf(p, 32, "/proc/self/fd/%d", fd); ssize_t n = readlink(p, b, 63); return n > 0 && (b[n] = 0, !strcmp(b, "/dev/mt7921_sdr")); }
static void files(void) { if (!lg) { char p[256]; snprintf(p, 256, "%s.iq", getenv("TAP")); iq = fopen(p, "a"); snprintf(p, 256, "%s.log", getenv("TAP")); lg = fopen(p, "a"); } }
ssize_t write(int fd, const void *b, size_t n) {
  static ssize_t (*f)(int, const void *, size_t); if (!f) f = dlsym(RTLD_NEXT, "write");
  ssize_t w = f(fd, b, n); if (w > 0 && getenv("TAP") && n >= 4 && is_card(fd)) { files(); fwrite(b, 1, w, iq); fflush(iq); } return w; }
int ioctl(int fd, unsigned long r, ...) {
  static int (*f)(int, unsigned long, ...); if (!f) f = dlsym(RTLD_NEXT, "ioctl"); va_list a; va_start(a, r); void *p = va_arg(a, void *); va_end(a);
  unsigned k = r & 0xff; int card = getenv("TAP") && ((r >> 8) & 0xff) == 'S' && is_card(fd); int v = f(fd, r, p);
  if (card && (k == 9 || k == 10 || k == 11 || k == 13)) { files(); if (k == 13) fprintf(lg, "null %d %d -> %d\n", ((int16_t *)p)[0], ((int16_t *)p)[1], v); else if (k == 11) fprintf(lg, "stop samples %llu end %u gaps %u late %u low %u -> %d\n", *(unsigned long long *)p, ((uint32_t *)p)[2], ((uint32_t *)p)[3], ((uint32_t *)p)[4], ((uint32_t *)p)[5], v); else fprintf(lg, "%s %u -> %d\n", k == 9 ? "gain" : "start", *(uint32_t *)p, v); fflush(lg); }
  return v; }
