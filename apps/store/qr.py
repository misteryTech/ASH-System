"""A small QR code maker (QR Code Model 2, byte mode), so the store needs no
extra library. Draws to PNG with Pillow, or to SVG text.

    matrix = make_matrix("http://192.168.1.10:8000/")
    png_bytes = to_png("http://...", scale=10)
    svg_text = to_svg("http://...")

Follows ISO/IEC 18004: Reed-Solomon error correction (level M by default,
which survives about 15% damage), block interleaving, and the mask with the
lowest penalty score.
"""

from io import BytesIO

# Error correction levels: (index into the tables, format bits).
LEVELS = {"L": (0, 1), "M": (1, 0), "Q": (2, 3), "H": (3, 2)}

# Per version 1-40 (index 0 unused), for levels L, M, Q, H.
_ECC_PER_BLOCK = (
    (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    (-1, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (-1, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
)
_NUM_BLOCKS = (
    (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    (-1, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    (-1, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
)

_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


class QRError(ValueError):
    pass


def _bit(value, i):
    return (value >> i) & 1 != 0


def _raw_modules(ver):
    """Modules left for data and error correction after the fixed patterns."""
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        result -= (25 * n - 10) * n - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver, lvl):
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[lvl][ver] * _NUM_BLOCKS[lvl][ver]


# --- Reed-Solomon over GF(256), polynomial 0x11D --------------------------

def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


# --- Encoding --------------------------------------------------------------

def _encode_data(data, lvl):
    """Pick the smallest version that fits and return (version, codewords)."""
    for ver in range(1, 41):
        count_bits = 8 if ver <= 9 else 16
        capacity = _data_codewords(ver, lvl) * 8
        if 4 + count_bits + len(data) * 8 <= capacity:
            break
    else:
        raise QRError("The text is too long for a QR code.")

    bits = []

    def put(value, length):
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    put(0b0100, 4)  # byte mode
    put(len(data), count_bits)
    for b in data:
        put(b, 8)
    put(0, min(4, capacity - len(bits)))  # terminator
    put(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    codewords = [0] * (len(bits) // 8)
    for i, bit in enumerate(bits):
        codewords[i >> 3] |= bit << (7 - (i & 7))
    return ver, codewords


def _add_ecc(data, ver, lvl):
    num_blocks = _NUM_BLOCKS[lvl][ver]
    ecc_len = _ECC_PER_BLOCK[lvl][ver]
    raw = _raw_modules(ver) // 8
    num_short = num_blocks - raw % num_blocks
    short_len = raw // num_blocks
    divisor = _rs_divisor(ecc_len)
    blocks, k = [], 0
    for i in range(num_blocks):
        size = short_len - ecc_len + (0 if i < num_short else 1)
        dat = data[k:k + size]
        k += size
        ecc = _rs_remainder(dat, divisor)
        if i < num_short:
            dat = dat + [0]  # placeholder, skipped below
        blocks.append(dat + ecc)
    result = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != short_len - ecc_len or j >= num_short:
                result.append(blk[i])
    return result


class _Grid:
    def __init__(self, ver):
        self.ver = ver
        self.size = ver * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def set_fixed(self, x, y, dark):
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    def alignment_positions(self):
        if self.ver == 1:
            return []
        n = self.ver // 7 + 2
        step = (self.ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
        return [6] + [self.size - 7 - (n - 2 - i) * step for i in range(n - 1)]

    def draw_patterns(self, fmt_bits):
        s = self.size
        for i in range(s):  # timing
            self.set_fixed(6, i, i % 2 == 0)
            self.set_fixed(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):  # finders + separators
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self.set_fixed(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = self.alignment_positions()
        last = len(pos) - 1
        for i, ax in enumerate(pos):
            for j, ay in enumerate(pos):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set_fixed(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(fmt_bits, 0)
        if self.ver >= 7:
            rem = self.ver
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.ver << 12 | rem
            for i in range(18):
                a, b = s - 11 + i % 3, i // 3
                self.set_fixed(a, b, _bit(bits, i))
                self.set_fixed(b, a, _bit(bits, i))

    def draw_format(self, fmt_bits, mask):
        data = fmt_bits << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        s = self.size
        for i in range(6):
            self.set_fixed(8, i, _bit(bits, i))
        self.set_fixed(8, 7, _bit(bits, 6))
        self.set_fixed(8, 8, _bit(bits, 7))
        self.set_fixed(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self.set_fixed(14 - i, 8, _bit(bits, i))
        for i in range(8):
            self.set_fixed(s - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self.set_fixed(8, s - 15 + i, _bit(bits, i))
        self.set_fixed(8, s - 8, True)  # always-dark module

    def draw_codewords(self, data):
        i, total = 0, len(data) * 8
        right = self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = (right + 1) & 2 == 0
            for vert in range(self.size):
                y = self.size - 1 - vert if upward else vert
                for j in range(2):
                    x = right - j
                    if not self.fixed[y][x] and i < total:
                        self.dark[y][x] = _bit(data[i >> 3], 7 - (i & 7))
                        i += 1
            right -= 2

    def apply_mask(self, mask):
        fn = _MASKS[mask]
        for y in range(self.size):
            row, fixed = self.dark[y], self.fixed[y]
            for x in range(self.size):
                if not fixed[x] and fn(x, y):
                    row[x] = not row[x]

    def penalty(self):
        s, d = self.size, self.dark
        score = 0
        lines = [d[y] for y in range(s)] + [[d[y][x] for y in range(s)] for x in range(s)]
        finder_a = "10111010000"
        finder_b = "00001011101"
        for line in lines:
            run, prev = 0, None
            for cell in line:
                if cell == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, prev = 1, cell
            if run >= 5:
                score += run - 2
            text = "0000" + "".join("1" if c else "0" for c in line) + "0000"
            score += 40 * (text.count(finder_a) + text.count(finder_b))
        for y in range(s - 1):
            for x in range(s - 1):
                c = d[y][x]
                if c == d[y][x + 1] == d[y + 1][x] == d[y + 1][x + 1]:
                    score += 3
        dark = sum(sum(row) for row in d)
        total = s * s
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        score += max(k, 0) * 10
        return score


def make_matrix(text, level="M"):
    """The QR code for `text` as rows of booleans (True = dark), without the
    quiet border."""
    try:
        lvl, fmt_bits = LEVELS[level]
    except KeyError:
        raise QRError(f"Unknown error correction level: {level}")
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    ver, codewords = _encode_data(data, lvl)
    full = _add_ecc(codewords, ver, lvl)

    best, best_score = None, None
    for mask in range(8):
        grid = _Grid(ver)
        grid.draw_patterns(fmt_bits)
        grid.draw_codewords(full)
        grid.apply_mask(mask)
        grid.draw_format(fmt_bits, mask)
        score = grid.penalty()
        if best_score is None or score < best_score:
            best, best_score = grid, score
    return best.dark


def to_png(text, scale=10, border=4, level="M"):
    from PIL import Image

    matrix = make_matrix(text, level)
    n = len(matrix)
    img = Image.new("1", (n + border * 2, n + border * 2), 1)
    px = img.load()
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                px[x + border, y + border] = 0
    img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    out = BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def to_svg(text, border=4, level="M"):
    matrix = make_matrix(text, level)
    n = len(matrix) + border * 2
    parts = []
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                parts.append(f"M{x + border},{y + border}h1v1h-1z")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
        f'shape-rendering="crispEdges"><rect width="100%" height="100%" fill="#fff"/>'
        f'<path d="{"".join(parts)}" fill="#000"/></svg>'
    )
