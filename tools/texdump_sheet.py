#!/usr/bin/env python3
"""Decode BOTS_GFX_DUMP_TEXTURES dumps of DXT5 textures (8-in-16 swap, Xenos 2D tiling) into a contact sheet.

usage: python tools/texdump_sheet.py sheet.png texdump5/*_f20_*.bin
File names: <hash>_<w>x<h>_f<format>_t<tiled>_e<endian>_p<pitch/32>.bin; only format 20 (DXT4/5) is decoded.
Needs Pillow. Written 6 Dec 2026 to find the box-climb tutorial picture (9E5482248716713F)."""
import struct, sys, os, io
from PIL import Image
def toff(x, y, pitch, lb):
    macro = ((x >> 5) + (y >> 5) * (pitch >> 5)) << (lb + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << lb
    off = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return ((off & ~0x1FF) << 3) + ((y & 16) << 7) + ((off & 0x1C0) << 2) + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (off & 0x3F)
def decode(path):
    n = os.path.basename(path)[:-4].split('_')
    w, h = map(int, n[1].split('x')); p = int(n[5][1:])
    d = bytearray(open(path, 'rb').read())
    d[0::2], d[1::2] = d[1::2], d[0::2]
    bw, bh = (w + 3) // 4, (h + 3) // 4
    pitch = max(32, (p * 32) // 4); pitch = (pitch + 31) & ~31
    out = bytearray(bw * bh * 16)
    for by in range(bh):
        for bx in range(bw):
            o = toff(bx, by, pitch, 4)
            out[(by * bw + bx) * 16:(by * bw + bx) * 16 + 16] = d[o:o + 16]
    hdr = b'DDS ' + struct.pack('<7I', 124, 0x1007, h, w, 0, 0, 0) + b'\0' * 44 + struct.pack('<2I', 32, 4) + b'DXT5' + b'\0' * 20 + struct.pack('<I', 0x1000) + b'\0' * 16
    return Image.open(io.BytesIO(hdr + bytes(out))).convert('RGBA')
if __name__ == '__main__':
    files = sorted(sys.argv[2:])
    ims = []
    for f in files:
        try: ims.append((os.path.basename(f)[:16], decode(f)))
        except Exception as e: print('fail', f, e)
    cols = 8; cell = 160
    sheet = Image.new('RGBA', (cols * cell, ((len(ims) + cols - 1) // cols) * (cell + 14)), (60, 60, 60, 255))
    from PIL import ImageDraw
    dr = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(ims):
        t = im.copy(); t.thumbnail((cell - 8, cell - 8))
        bg = Image.new('RGBA', t.size, (90, 90, 90, 255)); bg.alpha_composite(t)
        x, y = (i % cols) * cell, (i // cols) * (cell + 14)
        sheet.paste(bg, (x + 4, y + 4)); dr.text((x + 4, y + cell - 2), name, fill=(255, 255, 0, 255))
    sheet.save(sys.argv[1])
