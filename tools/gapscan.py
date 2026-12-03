"""Find function starts the codegen doesn't know: code after a terminator (blr/bctr/b) in stretches .pdata doesn't
cover, that isn't a known start, padding, a switch-case label or jump-table data.

Usage: python3 -I gapscan.py IMAGE.bin codegen.partition.json EXTRA.toml OUT.toml
(EXTRA.toml: the hand-written function list, whose starts count as known.)
Based on the Madden port's gapscan_madden.py rules (22 Nov): switch tables (absolute lwzx and MSVC lbzx/lhzx offset
tables) decoded and their cases treated as labels; pieces that branch back into the stretch to a non-start dropped.
"""
import bisect
import json
import re
import struct
import sys

BASE = 0x82000000
CODE = [(0x82190000, 0x82BFF66C), (0x82BFF800, 0x82C0F3E0)]
PDATA = (0x82136C00, 0x52038)
RDATA = (0x82000400, 0x82136B68)
DATA = (0x82C10000, 0x82D86B48)

img = open(sys.argv[1], "rb").read()
part = json.load(open(sys.argv[2]))["assignments"]
known = {int(k, 16) for k in part}
for m in re.finditer(r"^\s*0x([0-9A-Fa-f]{8})\s*=", open(sys.argv[3]).read(), re.M):
    known.add(int(m.group(1), 16))


def w(a):
    return struct.unpack_from(">I", img, a - BASE)[0]


def simm(x):
    return x - 0x10000 if x & 0x8000 else x


def in_code(a):
    return any(s <= a < e for s, e in CODE)


# .pdata coverage
cov = []
for i in range(PDATA[1] // 8):
    s, info = struct.unpack_from(">II", img, PDATA[0] - BASE + i * 8)
    if s:
        cov.append((s, s + ((info >> 8) & 0x3FFFFF) * 4))
cov.sort()
merged = []
for s, e in cov:
    if merged and s <= merged[-1][1]:
        merged[-1][1] = max(merged[-1][1], e)
    else:
        merged.append([s, e])
gaps = []
for cs, ce in CODE:
    pos = cs
    for s, e in merged:
        if e <= cs or s >= ce:
            continue
        if s > pos:
            gaps.append((pos, s))
        pos = max(pos, e)
    if pos < ce:
        gaps.append((pos, ce))


def is_term(x):
    return x in (0x4E800020, 0x4E800420) or ((x >> 26) == 18 and (x & 3) == 0)


def branch_target(a, x):
    op = x >> 26
    if op == 18 and not (x & 2):
        li = x & 0x3FFFFFC
        if li & 0x2000000:
            li -= 0x4000000
        return a + li, bool(x & 1)
    if op == 16 and not (x & 2):
        bd = x & 0xFFFC
        if bd & 0x8000:
            bd -= 0x10000
        return a + bd, bool(x & 1)
    return None, False


# Direct branch targets (non-link) across all code: labels.
labels = set()
for cs, ce in CODE:
    for a in range(cs, ce, 4):
        t, lk = branch_target(a, w(a))
        if t is not None and not lk:
            labels.add(t)

# Switch tables: find bctr with mtctr/lwzx or lbzx/lhzx shortly before; resolve register sources by lis/addi.
table_words = set()
case_labels = set()


def reg_value(a, reg, back=24):
    """lis/addi/ori value of reg, searching back from a (exclusive)."""
    lo = None
    for p in range(a - 4, a - 4 * back, -4):
        x = w(p)
        op, rd, ra = x >> 26, (x >> 21) & 31, (x >> 16) & 31
        if op == 14 and rd == reg and ra == reg and lo is None:  # addi reg,reg,lo
            lo = simm(x & 0xFFFF)
            continue
        if op == 24 and ra == reg and rd == reg and lo is None:  # ori reg,reg,lo (rS=rd field)
            lo = x & 0xFFFF
            continue
        if op == 15 and rd == reg and ra == 0:  # lis reg,hi
            return ((x & 0xFFFF) << 16) + (lo or 0) & 0xFFFFFFFF
        if op == 14 and rd == reg and ra == 0:  # li
            return simm(x & 0xFFFF)
    return None


def bound(a, back=30):
    for p in range(a - 4, a - 4 * back, -4):
        x = w(p)
        if (x >> 26) == 10:  # cmpli
            return (x & 0xFFFF) + 1
    return None


for cs, ce in CODE:
    for a in range(cs + 8, ce, 4):
        if w(a) != 0x4E800420:
            continue
        mt = None
        for p in range(a - 4, a - 24, -4):
            x = w(p)
            if (x & 0xFC1FFFFF) == 0x7C0903A6:  # mtctr rS
                mt = (p, (x >> 21) & 31)
                break
        if not mt:
            continue
        n = bound(mt[0]) or 0
        if not n or n > 2048:
            continue
        # absolute: lwzx rS, rA, rB
        for p in range(mt[0] - 4, mt[0] - 24, -4):
            x = w(p)
            if (x >> 26) == 31 and ((x >> 1) & 0x3FF) == 23 and ((x >> 21) & 31) == mt[1]:
                tb = reg_value(p, (x >> 16) & 31) or reg_value(p, (x >> 11) & 31)
                if tb and BASE <= tb < 0x84000000:
                    for i in range(n):
                        e = w(tb + 4 * i)
                        table_words.add(tb + 4 * i)
                        if in_code(e):
                            case_labels.add(e)
                break
            # offset table: lbzx/lhzx rT, rA, rB (+ slwi) ; add rS, rT, rBase
            if (x >> 26) == 31 and ((x >> 1) & 0x3FF) == 266 and ((x >> 21) & 31) == mt[1]:  # add
                r1, r2 = (x >> 16) & 31, (x >> 11) & 31
                for q in range(p - 4, p - 40, -4):
                    y = w(q)
                    xo = (y >> 1) & 0x3FF
                    if (y >> 26) == 31 and xo in (87, 279) and ((y >> 21) & 31) in (r1, r2):
                        tr = (y >> 21) & 31
                        basereg = r2 if tr == r1 else r1
                        tb = reg_value(q, (y >> 16) & 31) or reg_value(q, (y >> 11) & 31)
                        base = reg_value(p, basereg, 40)
                        shift = 0
                        for s in range(q + 4, p, 4):
                            z = w(s)
                            if (z >> 26) == 21 and ((z >> 16) & 31) == tr:
                                shift = (z >> 11) & 31
                        if tb and base and in_code(base):
                            size = 1 if xo == 87 else 2
                            for i in range(n):
                                off = img[tb - BASE + i] if size == 1 else struct.unpack_from(
                                    ">H", img, tb - BASE + 2 * i)[0]
                                case_labels.add(base + (off << shift))
                            for i in range(0, n * size + 3, 4):
                                table_words.add((tb + i) & ~3)
                        break
                break

known_sorted = sorted(known)


def is_known_start(a):
    i = bisect.bisect_left(known_sorted, a)
    return i < len(known_sorted) and known_sorted[i] == a


cands = []
for gs, ge in gaps:
    a = gs
    prev_term = True  # start of a gap follows a covered function
    while a < ge:
        x = w(a)
        if a in table_words or x == 0:
            prev_term = True
            a += 4
            continue
        if prev_term and not is_known_start(a) and a not in labels and a not in case_labels:
            # walk the piece to its terminator; drop if it branches back into the gap to a non-start
            ok, p = True, a
            while p < ge:
                y = w(p)
                if y == 0 or p in table_words:
                    ok = False
                    break
                t, lk = branch_target(p, y)
                if t is not None and not lk and gs <= t < a and not is_known_start(t):
                    ok = False
                    break
                if is_term(y):
                    break
                p += 4
            else:
                ok = False
            # XEX import thunks: two loader words then li/mtctr/bctr
            if ok and (x >> 24) in (0x00, 0x01, 0x02) and x not in (0,):
                ok = False
            if ok:
                cands.append(a)
        prev_term = is_term(x)
        a += 4

# Which candidates are pointed at from data (vtables, callbacks)?
ptr = set()
for s, e in (RDATA, DATA):
    for a in range(s, e - 3, 4):
        v = w(a)
        if 0x82190000 <= v < 0x82C0F3E0:
            ptr.add(v)

with open(sys.argv[4], "w") as f:
    f.write("# Function starts found by tools/gapscan.py: code after a blr/bctr/b in stretches .pdata\n"
            "# doesn't cover, not a known start, padding, branch label or switch case. 'ptr' = an address stored in\n"
            "# .rdata/.data (vtables, callbacks). Rerun on a new codegen.partition.json until it finds nothing new.\n\n"
            "[functions]\n")
    for c in cands:
        f.write(f'0x{c:08X} = {{ name = "sub_{c:08X}" }}{"  # ptr" if c in ptr else ""}\n')
print(f"gaps {len(gaps)} ({sum(e - s for s, e in gaps) // 4} words), known {len(known)}, labels {len(labels)}, "
      f"switch cases {len(case_labels)}, table words {len(table_words)}")
print(f"candidates {len(cands)}, of them pointed at from data {sum(c in ptr for c in cands)}")
