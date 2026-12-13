import io
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user

from . import qr
from .models import StoreSettings

# --- An independent decoder, written from the QR spec, to check qr.py ---------

# Level M block layout per version: (blocks, data codewords per block, ECC per block).
# Version 9 also has 2 blocks of 37.
M_BLOCKS = {1: [(1, 16)], 2: [(1, 28)], 3: [(1, 44)], 4: [(2, 32)], 5: [(2, 43)],
            6: [(4, 27)], 7: [(4, 31)], 9: [(3, 36), (2, 37)]}
M_ECC = {1: 10, 2: 16, 3: 26, 4: 18, 5: 24, 6: 16, 7: 18, 9: 22}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 9: [6, 26, 46]}
MASK = [
    lambda i, j: (i + j) % 2 == 0, lambda i, j: i % 2 == 0, lambda i, j: j % 3 == 0,
    lambda i, j: (i + j) % 3 == 0, lambda i, j: (i // 2 + j // 3) % 2 == 0,
    lambda i, j: (i * j) % 2 + (i * j) % 3 == 0, lambda i, j: ((i * j) % 2 + (i * j) % 3) % 2 == 0,
    lambda i, j: ((i + j) % 2 + (i * j) % 3) % 2 == 0,
]
EXP = [0] * 512
LOG = [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def gf_mul(a, b):
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def is_function(x, y, size, ver):
    if (x < 9 and y < 9) or (x >= size - 8 and y < 9) or (x < 9 and y >= size - 8):
        return True
    if x == 6 or y == 6:
        return True
    centers = ALIGN[ver]
    for cx in centers:
        for cy in centers:
            if (cx, cy) in ((6, 6), (6, centers[-1]), (centers[-1], 6)):
                continue
            if abs(x - cx) <= 2 and abs(y - cy) <= 2:
                return True
    if ver >= 7 and ((size - 11 <= x < size - 8 and y < 6) or (size - 11 <= y < size - 8 and x < 6)):
        return True
    return False


def decode(m):
    size = len(m)
    ver = (size - 17) // 4
    # Format info, both copies.
    a = [m[i][8] for i in range(6)] + [m[7][8], m[8][8], m[8][7]] + [m[8][14 - i] for i in range(9, 15)]
    b = [m[8][size - 1 - i] for i in range(8)] + [m[size - 15 + i][8] for i in range(8, 15)]
    assert a == b, "format copies differ"
    assert m[size - 8][8], "dark module missing"
    fmt = sum(bit << i for i, bit in enumerate(a)) ^ 0x5412
    data5 = fmt >> 10
    rem = data5
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    assert fmt == (data5 << 10 | rem), "format BCH wrong"
    assert data5 >> 3 == 0, "not level M"
    mask = MASK[data5 & 7]
    # Read the bits in the zigzag order.
    bits = []
    col = size - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for y in rows:
            for x in (col, col - 1):
                if not is_function(x, y, size, ver):
                    bits.append(m[y][x] ^ mask(y, x))
        up = not up
        col -= 2
    words = [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits) - 7, 8)]
    lens = [n for count, n in M_BLOCKS[ver] for _ in range(count)]
    ecc = M_ECC[ver]
    blocks = [[] for _ in lens]
    k = 0
    for i in range(max(lens)):
        for bi, n in enumerate(lens):
            if i < n:
                blocks[bi].append(words[k])
                k += 1
    for i in range(ecc):
        for blk in blocks:
            blk.append(words[k])
            k += 1
    for blk in blocks:  # every syndrome must be zero
        for r in range(ecc):
            s = 0
            for c in blk:
                s = gf_mul(s, EXP[r]) ^ c
            assert s == 0, "Reed-Solomon check failed"
    data = [w for blk, n in zip(blocks, lens) for w in blk[:n]]
    stream = "".join(f"{w:08b}" for w in data)
    assert stream[:4] == "0100", "not byte mode"
    count = int(stream[4:12], 2)
    return bytes(int(stream[12 + 8 * i:20 + 8 * i], 2) for i in range(count)).decode("utf-8")


class QREncoderTests(SimpleTestCase):
    def test_reed_solomon_matches_spec_example(self):
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr._rs_remainder(data, qr._rs_divisor(10)), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_round_trip_across_versions(self):
        for length, ver in ((10, 1), (25, 2), (40, 3), (60, 4), (80, 5), (100, 6), (120, 7), (170, 9)):
            text = ("http://192.168.1.10:8000/" + "abcdefghij" * 20)[:length]
            m = qr.make_matrix(text)
            self.assertEqual(len(m), ver * 4 + 17, length)
            self.assertEqual(decode(m), text)

    def test_unicode_and_too_long(self):
        self.assertEqual(decode(qr.make_matrix("Ñ café ₱")), "Ñ café ₱")
        with self.assertRaises(qr.QRError):
            qr.make_matrix("x" * 3000)

    def test_png_and_svg(self):
        img = Image.open(io.BytesIO(qr.to_png("http://x/", scale=5)))
        self.assertEqual(img.size, ((21 + 8) * 5,) * 2)
        self.assertTrue(qr.to_svg("http://x/").startswith("<svg"))


class ShopQRAdminTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user(User.Roles.ADMIN))

    def test_only_admin(self):
        for role in (User.Roles.OWNER, User.Roles.CASHIER):
            self.client.force_login(make_user(role))
            for name in ("store:shop_qr", "store:shop_qr_image", "store:shop_qr_poster"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    @mock.patch("apps.store.shop_link.local_ips", return_value=["192.168.1.50"])
    def test_detected_address_used_by_default(self, _ips):
        # The admin browses on the server PC itself; phones can't reach 127.0.0.1.
        resp = self.client.get(reverse("store:shop_qr"), HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(resp.context["target"], "http://192.168.1.50:8000/")
        self.assertEqual(resp.context["detected"], ["http://192.168.1.50:8000/"])
        # Browsing by the network address: that address is offered first.
        with self.settings(ALLOWED_HOSTS=["*"]):
            resp = self.client.get(reverse("store:shop_qr"), HTTP_HOST="192.168.1.60:8000")
        self.assertEqual(resp.context["target"], "http://192.168.1.60:8000/")

    @mock.patch("apps.store.shop_link.local_ips", return_value=["192.168.1.50"])
    def test_saved_address_wins_and_can_be_cleared(self, _ips):
        resp = self.client.post(reverse("store:shop_qr"), {"shop_public_url": "https://shop.example.com/", "qr_caption": "Scan me"})
        self.assertRedirects(resp, reverse("store:shop_qr"))
        self.assertEqual(StoreSettings.load().shop_public_url, "https://shop.example.com/")
        self.assertEqual(self.client.get(reverse("store:shop_qr")).context["target"], "https://shop.example.com/")
        poster = self.client.get(reverse("store:shop_qr_poster"))
        self.assertContains(poster, "Scan me")
        self.assertContains(poster, "<svg")
        self.client.post(reverse("store:shop_qr"), {"shop_public_url": "", "qr_caption": "Scan me"})
        self.assertEqual(StoreSettings.load().shop_public_url, "")

    def test_bad_address_rejected(self):
        resp = self.client.post(reverse("store:shop_qr"), {"shop_public_url": "ftp://x.com/", "qr_caption": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(StoreSettings.load().shop_public_url, "")

    def test_image_downloads(self):
        resp = self.client.get(reverse("store:shop_qr_image"), {"url": "http://10.0.0.5:8000/", "download": "1"})
        self.assertEqual(resp["Content-Type"], "image/png")
        self.assertIn("shop-qr.png", resp["Content-Disposition"])
        svg = self.client.get(reverse("store:shop_qr_image"), {"url": "http://10.0.0.5:8000/", "format": "svg"})
        self.assertEqual(svg["Content-Type"], "image/svg+xml")


class QueueBoardQRTests(TestCase):
    def test_public_board_qr_points_to_shop(self):
        settings_obj = StoreSettings.load()
        settings_obj.shop_public_url = "http://192.168.1.77:8000/"
        settings_obj.save()
        resp = self.client.get(reverse("shop:queue_qr"))  # no login
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/png")
        self.assertContains(self.client.get(reverse("shop:queue_display")), reverse("shop:queue_qr"))
