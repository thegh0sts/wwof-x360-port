#!/usr/bin/env python3
"""XEX2 header dump + decrypt/decompress (retail AES, basic or no compression).

usage: python -I xexinfo.py default.xex [out.bin]
Needs the `cryptography` package.
"""
import struct, sys
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

RETAIL_KEY = bytes.fromhex("20B185A59D28FDC340583FBB0896BF91")
DEVKIT_KEY = bytes(16)

KEYS = {
    0x000002FF: "resource info", 0x000003FF: "file format info", 0x00000405: "base reference",
    0x000005FF: "delta patch descriptor", 0x000080FF: "bounding path", 0x00008105: "device id",
    0x00010001: "original base address", 0x00010100: "entry point", 0x00010201: "image base address",
    0x000103FF: "import libraries", 0x00018002: "checksum timestamp", 0x00018102: "enabled for callcap",
    0x00018200: "enabled for fastcap", 0x000183FF: "original PE name", 0x000200FF: "static libraries",
    0x00020104: "TLS info", 0x00020200: "default stack size", 0x00020301: "default filesystem cache size",
    0x00020401: "default heap size", 0x00028002: "page heap size and flags", 0x00030000: "system flags",
    0x00040006: "execution info", 0x00040201: "title workspace size", 0x00040310: "game ratings",
    0x00040404: "LAN key", 0x000405FF: "xbox360 logo", 0x000406FF: "multidisc media ids",
    0x000407FF: "alternate title ids", 0x00040801: "additional title memory", 0x00E10402: "exports by name",
}


def u32(b, o): return struct.unpack_from(">I", b, o)[0]
def u16(b, o): return struct.unpack_from(">H", b, o)[0]


def aes(key, data, cbc):
    mode = modes.CBC(bytes(16)) if cbc else modes.ECB()
    d = Cipher(algorithms.AES(key), mode).decryptor()
    return d.update(data) + d.finalize()


def main():
    x = open(sys.argv[1], "rb").read()
    assert x[:4] == b"XEX2", x[:4]
    mod_flags, pe_off, _, sec_off, nhdr = struct.unpack_from(">5I", x, 4)
    print(f"module flags {mod_flags:08X}  PE data @ {pe_off:#x}  security @ {sec_off:#x}  {nhdr} headers")
    hdr = {}
    for i in range(nhdr):
        k, v = struct.unpack_from(">II", x, 24 + 8 * i)
        hdr[k] = v
    def data(k):
        v = hdr[k]
        s = k & 0xFF
        if s in (0, 1):
            return None
        if s == 0xFF:
            return x[v:v + u32(x, v)]
        return x[v:v + s * 4]
    for k, v in hdr.items():
        name = KEYS.get(k, "?")
        print(f"  {k:08X} {name:32s} {v:#010x}")
    if 0x00040006 in hdr:
        e = data(0x00040006)
        media, ver, basever, tid = struct.unpack_from(">4I", e, 0)
        plat, etype, disc, ndisc = e[16], e[17], e[18], e[19]
        sv = lambda n: f"{n >> 28}.{(n >> 24) & 15}.{(n >> 8) & 0xFFFF}.{n & 0xFF}"
        print(f"title ID {tid:08X}  media ID {media:08X}  version {sv(ver)}  base {sv(basever)}  disc {disc}/{ndisc}")
    if 0x000183FF in hdr:
        b = data(0x000183FF)
        print("original PE name:", b[4:].split(b"\0")[0].decode())
    if 0x000200FF in hdr:
        b = data(0x000200FF)
        print("static libraries:")
        for o in range(4, len(b) - 15, 16):
            n = b[o:o + 8].split(b"\0")[0].decode(errors="replace")
            ma, mi, bu, qf = struct.unpack_from(">4H", b, o + 8)
            print(f"   {n:10s} {ma}.{mi}.{bu}.{qf & 0xFF}")
    if 0x000103FF in hdr:
        b = data(0x000103FF)
        slen, cnt = u32(b, 4), u32(b, 8)
        names = [n.decode() for n in b[12:12 + slen].split(b"\0") if n]
        print("imports:", ", ".join(names))
    for k in (0x00020200, 0x00040201, 0x00010100, 0x00010201, 0x00020401):
        if k in hdr:
            print(f"{KEYS[k]}: {hdr[k]:#x}")

    s = sec_off
    image_size = u32(x, s + 4)
    image_flags = u32(x, s + 0x10C)
    load = u32(x, s + 0x110)
    file_key = x[s + 0x150:s + 0x160]
    regions = u32(x, s + 0x178)
    media = u32(x, s + 0x17C)
    print(f"image size {image_size:#x}  load {load:#x}  image flags {image_flags:08X}  regions {regions:08X}  allowed media {media:08X}")

    ff = data(0x000003FF)
    fsize, enc, comp = u32(ff, 0), u16(ff, 4), u16(ff, 6)
    print(f"encryption {enc} ({['none', 'AES'][enc] if enc < 2 else '?'})  compression {comp} "
          f"({ {0: 'none', 1: 'basic', 2: 'LZX', 3: 'delta'}.get(comp, '?') })")
    if len(sys.argv) < 3:
        return
    raw = x[pe_off:]
    if enc == 1:
        best = None
        for kname, key in (("retail", RETAIL_KEY), ("devkit", DEVKIT_KEY)):
            sk = aes(key, file_key, False)
            n = len(raw) & ~15
            out = aes(sk, raw[:n], True) + raw[n:]
            img = expand(out, ff, fsize, comp)
            if img[:2] == b"MZ":
                best = img
                print("key:", kname)
                break
        assert best is not None, "no key gave an MZ image"
        img = best
    else:
        img = expand(raw, ff, fsize, comp)
    open(sys.argv[2], "wb").write(img)
    print(f"wrote {sys.argv[2]} ({len(img)} bytes)")


def expand(buf, ff, fsize, comp):
    if comp == 0:
        return buf
    if comp != 1:
        raise SystemExit("LZX/delta compression not handled")
    out = bytearray()
    p = 0
    for o in range(8, fsize, 8):
        ds, zs = struct.unpack_from(">II", ff, o)
        out += buf[p:p + ds]
        out += bytes(zs)
        p += ds
    return bytes(out)


if __name__ == "__main__":
    main()
