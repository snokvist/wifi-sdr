#!/bin/bash
# waybeam-sdr evidence/shaped-tx: a record of the run. It needs files that aren't here (the band check, the other end's login, a txdemo build).
# shaperun.sh OUT native|shaped RECORDS: the Radxa's 8812BU sends the records (10 ms apart, lowest power index) and stops at the end of the file; this PC's 8812BU records. TRANSMITS; owner's OK 2026-12-26 for one run of each. Ends by itself: end of file, 25 s limit on the sender, 9 s of recording more.
set -u; O=$1; K=$2; REC=$3; M=~/.cache/mt-tx; C=~/dev/wifi-sdr/tools/coord.sh; S=$M/radxa; RR=USER@OTHER_END; RXT=~/dev/wifi-sdr/build/wsdr_rxtest
[ -e $O ] && exit 1; [ $K = native ] && { F=5740; R=2; CH=5745; E="DEVOURER_CHANNEL=149 DEVOURER_NB_BW=5 DEVOURER_TX_RATE=12M"; } || { F=5755; R=1; CH=5755; E="DEVOURER_CHANNEL=149 DEVOURER_HOP_BW=40 DEVOURER_HOP_OFFSET=1 DEVOURER_TX_RATE=MCS7/40/SGI DEVOURER_TX_STDIN_MAX=20000"; }
bash $M/modem/link/quiet.sh || exit 1; $C lock 8812bu claude "8812BU transmit test, receiver" || exit 1; mkdir -p $O; D=/dev/shm/shape-$$; mkdir $D; trap '$C unlock 8812bu claude' EXIT
cat > $D/r.sh <<R
cd ~/mt7921-tx/low; I=2-1:1.0; D=\$(readlink -f /sys/bus/usb/devices/\$I/driver); trap '[ -d "\$D" ] && echo \$I > \$D/bind; systemctl start wsdr-node; sleep 1; echo "node \$(systemctl is-active wsdr-node), driver \$(basename \$(readlink -f /sys/bus/usb/devices/\$I/driver))"' EXIT
systemctl stop wsdr-node; echo \$I > \$D/unbind; date +%s.%N; env DEVOURER_PID=0xb812 DEVOURER_TX_STDIN=1 DEVOURER_TX_PWR=0 DEVOURER_TX_GAP_US=10000 $E timeout -k 2 25 ./txdemo < rec.bin 2>&1 | tail -40; date +%s.%N
R
scp -q $(cat $S/sshopts) $M/shape8812/build-dev/txdemo $D/r.sh $RR:mt7921-tx/low/ 2>/dev/null; scp -q $(cat $S/sshopts) $REC $RR:mt7921-tx/low/rec.bin 2>/dev/null
$RXT --pid 0xb812 --bus 2 --port 1 --freq $((F*1000000)) --rate $R --gain ${GAIN:-30} --seconds ${SECS:-15} --rec $D/z --rec-format u64 > $O/rx.txt 2>&1 & P=$!; sleep 3
echo "- $(date '+%F %T') ON AIR shaperun $K: Radxa's 8812BU, $CH MHz, $(stat -c %s $REC) bytes of records, power index 0." >> ~/dev/netgear/notes/mt7922-dma-tx.md
timeout 45 ssh -n $(cat $S/sshopts) $RR 'sudo bash ~/mt7921-tx/low/r.sh' 2>&1 | grep -v 'quantum\|upgraded\|store now' > $O/tx.txt; wait $P; tail -1 $O/rx.txt | grep -oE '"(banks|restarts|drops|gaps|error)":[^,}]*' | paste -sd' '; tail -12 $O/tx.txt | cut -c1-220; echo "recording $D/z*: $(du -sh $D | cut -f1)"; echo $D > $O/where
