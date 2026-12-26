# records for txdemo's stdin: mkrec.py native OUT N   (bodies of 100 bytes: number + pseudorandom)
import struct, sys, random
o = open(sys.argv[2], 'wb')
for k in range(int(sys.argv[3])): b = struct.pack('<I', k) + random.Random(k).randbytes(96); o.write(struct.pack('<I', len(b)) + b)
