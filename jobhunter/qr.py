"""A small QR code maker (byte mode, error correction level M, versions 1 to 10), drawn as SVG.

Used for the phone link on the Phone access page, so no extra package is needed.
"""

# Per version, level M: (total codewords, ecc codewords per block, [(blocks, data codewords per block), ...])
_TABLE = {
    1: (26, 10, [(1, 16)]), 2: (44, 16, [(1, 28)]), 3: (70, 26, [(1, 44)]), 4: (100, 18, [(2, 32)]),
    5: (134, 24, [(2, 43)]), 6: (172, 16, [(4, 27)]), 7: (196, 18, [(4, 31)]), 8: (242, 22, [(2, 38), (2, 39)]),
    9: (292, 22, [(3, 36), (2, 37)]), 10: (346, 26, [(4, 43), (1, 44)]),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
          9: [6, 26, 46], 10: [6, 28, 50]}

# GF(256) arithmetic for Reed-Solomon
_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_ecc(data, n):
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            nxt[j + 1] ^= _mul(g, _EXP[i])
        gen = nxt
    rem = list(data) + [0] * n
    for i in range(len(data)):
        c = rem[i]
        if c:
            for j in range(1, len(gen)):
                rem[i + j] ^= _mul(gen[j], c)
    return rem[len(data):]


def _codewords(data, ver):
    total, necc, groups = _TABLE[ver]
    cap = sum(b * d for b, d in groups)
    bits = []

    def put(v, n):
        bits.extend((v >> (n - 1 - i)) & 1 for i in range(n))

    put(0b0100, 4)
    put(len(data), 8 if ver < 10 else 16)
    for byte in data:
        put(byte, 8)
    put(0, min(4, cap * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(cw) < cap:
        cw.append(pad[(len(cw) - len(bits) // 8) % 2])
    blocks, pos = [], 0
    for b, d in groups:
        for _ in range(b):
            blocks.append(cw[pos:pos + d])
            pos += d
    eccs = [_rs_ecc(blk, necc) for blk in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out.extend(b[i] for b in blocks if i < len(b))
    for i in range(necc):
        out.extend(e[i] for e in eccs)
    return out


def _bch_format(mask):
    data = (0b00 << 3) | mask        # level M = 00
    v = data << 10
    for i in range(14, 9, -1):
        if v & (1 << i):
            v ^= 0x537 << (i - 10)
    return ((data << 10) | v) ^ 0x5412


def _bch_version(ver):
    v = ver << 12
    for i in range(17, 11, -1):
        if v & (1 << i):
            v ^= 0x1F25 << (i - 12)
    return (ver << 12) | v


_MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
          lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
          lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
          lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]


def _base(ver):
    n = 17 + 4 * ver
    m = [[None] * n for _ in range(n)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = r0 + r, c0 + c
                if 0 <= rr < n and 0 <= cc < n:
                    on = 0 <= r <= 6 and 0 <= c <= 6 and (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
                    m[rr][cc] = on
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = i % 2 == 0
    al = _ALIGN[ver]
    last = len(al) - 1
    for i, r in enumerate(al):
        for j, c in enumerate(al):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    m[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    m[n - 8][8] = True                      # dark module
    for i in range(9):                      # reserve format areas
        if m[8][i] is None:
            m[8][i] = False
        if m[i][8] is None:
            m[i][8] = False
    for i in range(8):
        m[8][n - 1 - i] = False
        m[n - 1 - i][8] = False
    if ver >= 7:
        for i in range(18):
            m[i // 3][n - 11 + i % 3] = False
            m[n - 11 + i % 3][i // 3] = False
    return m


def _place(m, cw, mask_fn):
    n = len(m)
    fixed = [[v is not None for v in row] for row in m]
    bits = [(b >> (7 - i)) & 1 for b in cw for i in range(8)]
    out = [row[:] for row in m]
    k, up, c = 0, True, n - 1
    while c > 0:
        if c == 6:
            c -= 1
        for i in range(n):
            r = n - 1 - i if up else i
            for cc in (c, c - 1):
                if not fixed[r][cc]:
                    bit = bits[k] if k < len(bits) else 0
                    k += 1
                    out[r][cc] = bool(bit) ^ mask_fn(r, cc)
        up = not up
        c -= 2
    return out


def _put_format_row(m, f):
    """Both copies of the 15 format bits, at the positions the QR standard gives."""
    n = len(m)
    for i in range(15):
        bit = bool((f >> i) & 1)
        if i < 6:
            m[i][8] = bit
        elif i == 6:
            m[7][8] = bit
        elif i == 7:
            m[8][8] = bit
        elif i == 8:
            m[8][7] = bit
        else:
            m[8][14 - i] = bit
        if i < 8:
            m[8][n - 1 - i] = bit
        else:
            m[n - 15 + i][8] = bit


def _penalty(m):
    n, p = len(m), 0
    for grid in (m, [list(r) for r in zip(*m)]):
        for row in grid:
            run, prev = 0, None
            for v in row:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        p += run - 2
                    run, prev = 1, v
            if run >= 5:
                p += run - 2
        for row in grid:
            s = "".join("1" if v else "0" for v in row)
            for pat in ("10111010000", "00001011101"):
                i = s.find(pat)
                while i != -1:
                    p += 40
                    i = s.find(pat, i + 1)
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                p += 3
    dark = sum(v for row in m for v in row)
    p += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return p


def matrix(text, mask=None):
    """The QR code for `text` as a list of rows of True (dark) / False."""
    data = text.encode("utf-8")
    ver = next((v for v in _TABLE if sum(b * d for b, d in _TABLE[v][2]) >= len(data) + 2 + (v >= 10)), None)
    if not ver:
        raise ValueError("text too long for a QR code here")
    cw = _codewords(data, ver)
    base = _base(ver)
    best = None
    for mk in ([mask] if mask is not None else range(8)):
        m = _place(base, cw, _MASKS[mk])
        _put_format_row(m, _bch_format(mk))
        if ver >= 7:
            n, v = len(m), _bch_version(ver)
            for i in range(18):
                bit = bool((v >> i) & 1)
                m[i // 3][n - 11 + i % 3] = bit
                m[n - 11 + i % 3][i // 3] = bit
        m[len(m) - 8][8] = True
        score = _penalty(m)
        if best is None or score < best[0]:
            best = (score, m)
    return best[1]


def svg(text, size=200):
    """Always black on white, in light and dark mode alike: phone cameras read that most reliably."""
    import html
    m = matrix(text)
    n, q = len(m), 4
    cells = "".join(f"M{c + q} {r + q}h1v1h-1z" for r, row in enumerate(m) for c, v in enumerate(row) if v)
    total = n + 2 * q
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" width="{size}" height="{size}" '
            f'shape-rendering="crispEdges" role="img" aria-label="QR code for {html.escape(text)}"><rect width="100%" height="100%" '
            f'fill="#fff"/><path d="{cells}" fill="#000"/></svg>')
