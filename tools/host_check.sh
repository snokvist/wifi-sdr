#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# host_check.sh — what this host offers a wifi-sdr station: USB controllers and where each adapter
# sits on them, CPU and SIMD, memory and tmpfs, the usbfs memory limit, and the adapters with their
# stable identity (efuse MAC). Read-only, except --ident, which brings each adapter up (~5 s each)
# with `wsdr_probe ident` (as root; take the coord locks first) to read its MAC.
#
#   tools/host_check.sh [--ident] [--probe build/wsdr_probe] [--json FILE]
#
# Warnings: an adapter behind a hub, below USB 3, on a controller known to wedge large C2H transfers
# (AMD 1022:15b9) or not yet soaked, and a usbfs_memory_mb too small for the adapters present.
set -u
IDENT=0
PROBE="$(dirname "$0")/../build/wsdr_probe"
JSON=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ident) IDENT=1 ;;
    --probe) PROBE="$2"; shift ;;
    --json) JSON="$2"; shift ;;
    *) echo "usage: $0 [--ident] [--probe PATH] [--json FILE]" >&2; exit 2 ;;
  esac
  shift
done

# Adapter USB ids: Realtek 88x2 parts and their OEM aliases (src/session.h kUsbAliases)
declare -A KNOWN=(
  [0bda:b812]="RTL8812BU" [0bda:c812]="RTL8812CU" [0bda:a81a]="RTL8812EU"
  [2357:0138]="RTL8812BU (Archer T3U Plus)" [2357:0115]="RTL8812BU (Archer T4U v3)" [2357:012d]="RTL8812BU (Archer T3U)"
)
# xHCI controllers by what this repo has measured on them (FINDINGS "USB 3 depends on the host port")
declare -A XHCI_NOTE=(
  [1022:15b9]="BAD: wedges large C2H transfers (measured)"
  [1022:15c0]="ok at 40 MS/s; RX-DMA stalls ~1 per 25-90 s on its SuperSpeed port (measured)"
  [1022:15c1]="ok at 40 MS/s, 0 stalls in 240 s (measured)"
  [8086:51ed]="ok at 40 MS/s for 3 s (user report, wifi-sdr#23)"
)

WARN=()
warn() { WARN+=("$1"); }
J_ADAPTERS=""
J_XHCI=""

echo "== CPU"
MODEL=$(grep -m1 "model name" /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')
[ -z "$MODEL" ] && MODEL=$(grep -m1 -i "^model\|^hardware" /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')
CORES=$(nproc --all)
FLAGS=$(grep -m1 -E "^flags|^Features" /proc/cpuinfo | cut -d: -f2-)
SIMD=""
for f in sse2 ssse3 sse4_1 sse4_2 avx avx2 fma avx512f avx512bw neon asimd sve; do
  case " $FLAGS " in *" $f "*) SIMD="$SIMD $f" ;; esac
done
SIMD=${SIMD# }
MHZ=$(awk -F: '/cpu MHz/ {s+=$2; n++} END {if (n) printf "%.0f", s/n}' /proc/cpuinfo)
echo "model: $MODEL"
echo "cores: $CORES (online $(nproc)), mean clock now ${MHZ:-?} MHz"
echo "simd: ${SIMD:-none found}"
case " $SIMD " in *" avx2 "*) ;; *) warn "no AVX2: numpy analysis will be slower; recording is unaffected (the writer is scalar)" ;; esac

echo "== Memory"
MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
AVAIL_KB=$(awk '/MemAvailable/ {print $2}' /proc/meminfo)
echo "ram: $((MEM_KB / 1024)) MiB total, $((AVAIL_KB / 1024)) MiB available"
SHM_KB=$(df -k --output=avail /dev/shm 2>/dev/null | tail -1 | tr -d ' ')
echo "tmpfs /dev/shm: ${SHM_KB:-0} KiB free = $(( ${SHM_KB:-0} / 1024 / 320 )) s of one adapter at 40 MS/s both paths (320 MB/s)"
USBFS=$(cat /sys/module/usbcore/parameters/usbfs_memory_mb 2>/dev/null || echo "?")
echo "usbfs_memory_mb: $USBFS (0 = unlimited)"

echo "== USB host controllers"
for d in /sys/bus/pci/devices/*; do
  c=$(cat "$d/class")
  case "$c" in 0x0c0330|0x0c0340) ;; *) continue ;; esac
  id="$(cat "$d/vendor" | sed 's/0x//'):$(cat "$d/device" | sed 's/0x//')"
  buses=$(ls "$d" | grep -E '^usb[0-9]+$' | sed 's/usb//' | tr '\n' ' ')
  kind=$([ "$c" = 0x0c0330 ] && echo xHCI || echo USB4)
  note="${XHCI_NOTE[$id]:-not soaked by this repo: run a 60 s 40 MS/s soak before trusting it}"
  echo "$(basename "$d") $kind $id buses: ${buses:-none} — $note"
  J_XHCI="$J_XHCI{\"pci\":\"$(basename "$d")\",\"kind\":\"$kind\",\"id\":\"$id\",\"buses\":\"${buses% }\",\"note\":\"$note\"},"
done

echo "== Adapters"
N=0
# the invoking user's cache, also under sudo (doa_record.py reads the same file)
UHOME="$HOME"; [ -n "${SUDO_USER:-}" ] && UHOME=$(getent passwd "$SUDO_USER" | cut -d: -f6)
CACHE="${XDG_CACHE_HOME:-$UHOME/.cache}/wsdr/units.tsv"
for u in /sys/bus/usb/devices/*; do
  [ -f "$u/idVendor" ] || continue
  id="$(cat "$u/idVendor"):$(cat "$u/idProduct")"
  name="${KNOWN[$id]:-}"
  [ -n "$name" ] || continue
  N=$((N + 1))
  dev=$(basename "$u")
  bus=$(cat "$u/busnum"); devnum=$(cat "$u/devnum"); speed=$(cat "$u/speed")
  port=${dev#*-}
  serial=$(cat "$u/serial" 2>/dev/null || echo "")
  real=$(readlink -f "$u")
  pci=$(echo "$real" | grep -oE '[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-9]' | tail -1)
  ctl="$(sed 's/0x//' "/sys/bus/pci/devices/$pci/vendor"):$(sed 's/0x//' "/sys/bus/pci/devices/$pci/device")"
  # behind a hub: the port path has a dot (1-2.3), i.e. the parent is not the root hub
  hub=0; case "$port" in *.*) hub=1 ;; esac
  driver=""; [ -e "$u/$dev:1.0/driver" ] && driver=$(basename "$(readlink -f "$u/$dev:1.0/driver")")
  mac=""
  if [ -f "$CACHE" ]; then # valid while the same enumeration lasts (same bus, port and devnum)
    mac=$(awk -v k="$bus-$port-$devnum" '$1 == k {print $2}' "$CACHE" | tail -1)
  fi
  if [ $IDENT = 1 ] && [ -z "$mac" ]; then
    rtl=$(echo "$id" | grep -q '^0bda' && echo "0x${id#*:}" || echo 0xb812)
    out=$("$PROBE" ident --pid "$rtl" --bus "$bus" --port "$port" 2>/dev/null | grep '"ident"')
    mac=$(echo "$out" | grep -oE '"mac":"[^"]*"' | cut -d'"' -f4)
    if [ -n "$mac" ]; then
      mkdir -p "$(dirname "$CACHE")" && echo -e "$bus-$port-$devnum\t$mac" >> "$CACHE"
      [ -n "${SUDO_USER:-}" ] && chown -R "$SUDO_USER" "$(dirname "$CACHE")"
    fi
  fi
  echo "$name $id bus $bus port $port (devnum $devnum) ${speed}M on $pci [$ctl] hub=$hub serial=${serial:-none} driver=${driver:-none} mac=${mac:-unknown (run with --ident)}"
  [ "$hub" = 1 ] && warn "$dev ($name) is behind a hub: hubs share one link; untested at 40 MS/s"
  [ "$speed" -lt 5000 ] && warn "$dev ($name) is at ${speed}M: 40 MS/s needs USB 3 (an 8812BU switches with wsdr_usbmode --to 3; the bench 8812CU's efuse forbids it)"
  [ "$ctl" = "1022:15b9" ] && warn "$dev ($name) is on AMD 1022:15b9, which wedges large C2H transfers: use another port"
  [ -z "${XHCI_NOTE[$ctl]:-}" ] && warn "$dev ($name) is on $ctl, not soaked by this repo"
  [ -n "$driver" ] && [ "$driver" != usbfs ] && warn "$dev ($name) is bound to $driver: tools/rtw88_guard.sh on, then replug"
  [ "$serial" = 123456 ] && SERIAL_DUP=1
  J_ADAPTERS="$J_ADAPTERS{\"name\":\"$name\",\"usb_id\":\"$id\",\"bus\":$bus,\"port\":\"$port\",\"devnum\":$devnum,\"speed_mbps\":$speed,\"controller\":\"$pci\",\"controller_id\":\"$ctl\",\"behind_hub\":$hub,\"serial\":\"$serial\",\"driver\":\"${driver:-}\",\"mac\":\"$mac\"},"
done
[ "${SERIAL_DUP:-0}" = 1 ] && echo "note: serial 123456 is shared by many units, so the efuse MAC (--ident) is the identity"
[ $N = 0 ] && warn "no supported adapter found"
# usbfs: each 40 MS/s stream posts 256 x 16 KiB bulk-IN transfers (4 MiB)
if [ "$USBFS" != "?" ] && [ "$USBFS" != 0 ] && [ $((N * 4 + 4)) -gt "$USBFS" ]; then
  warn "usbfs_memory_mb $USBFS < $((N * 4 + 4)) for $N adapter(s) at 40 MS/s: echo $((N * 8 + 8)) | sudo tee /sys/module/usbcore/parameters/usbfs_memory_mb (until reboot)"
fi

echo "== Topology (lsusb -t)"
lsusb -t 2>/dev/null

echo "== Warnings"
if [ ${#WARN[@]} = 0 ]; then echo "none"; else printf -- '- %s\n' "${WARN[@]}"; fi

if [ -n "$JSON" ]; then
  W=""
  for w in "${WARN[@]}"; do W="$W\"$(echo "$w" | sed 's/"/\\"/g')\","; done
  echo "{\"host\":\"$(hostname)\",\"date\":\"$(date -Iseconds)\",\"kernel\":\"$(uname -r)\",\"cpu\":{\"model\":\"$MODEL\",\"cores\":$CORES,\"simd\":\"$SIMD\"},\"ram_mib\":$((MEM_KB / 1024)),\"shm_free_kib\":${SHM_KB:-0},\"usbfs_memory_mb\":\"$USBFS\",\"controllers\":[${J_XHCI%,}],\"adapters\":[${J_ADAPTERS%,}],\"warnings\":[${W%,}]}" > "$JSON"
fi
