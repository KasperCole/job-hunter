"""Offline tests for phone access (home-network sign-in, PC-only pages) and the QR code maker."""
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jobhunter import backup, config, phone, qr  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


class PasswordAndQrTests(unittest.TestCase):
    def test_password_hash_and_rules(self):
        d = {"password": phone.hash_password("correct horse")}
        self.assertNotIn("correct horse", str(d))
        self.assertTrue(phone.check_password(d, "correct horse"))
        self.assertFalse(phone.check_password(d, "wrong one"))
        self.assertFalse(phone.check_password({}, ""))
        self.assertTrue(phone.password_problem("short"))
        self.assertTrue(phone.password_problem("password"))
        self.assertEqual(phone.password_problem("a long passphrase"), "")

    def test_private_addresses_only(self):
        for ip in ("192.168.1.5", "10.0.0.2", "172.16.4.4", "172.31.0.1"):
            self.assertTrue(phone.is_private(ip), ip)
        for ip in ("8.8.8.8", "172.32.0.1", "127.0.0.1", "", "nonsense"):
            self.assertFalse(phone.is_private(ip), ip)

    def test_qr_matrix(self):
        self.assertEqual(len(qr.matrix("http://192.168.1.25:8766/")), 25)       # version 2
        m = qr.matrix("A")
        self.assertEqual(len(m), 21)
        self.assertTrue(all(m[r][c] for r, c in ((0, 0), (0, 6), (6, 0), (6, 6))))   # finder pattern corners
        self.assertIn("<svg", qr.svg("http://10.0.0.5:8766/"))

    def test_phone_file_never_backed_up(self):
        home = tempfile.mkdtemp()
        config.set_home(home)
        phone.save(home, {"enabled": True, "password": phone.hash_password("a long passphrase"), "devices": []})
        import io
        import zipfile
        self.assertNotIn("phone.json", zipfile.ZipFile(io.BytesIO(backup.make_zip(home))).namelist())
        self.assertIsNone(backup._safe_name("phone.json"))


class LanServerTests(unittest.TestCase):
    """A second server that stands in for the home-network one (it really listens on 127.0.0.1)."""

    @classmethod
    def setUpClass(cls):
        config.set_home(tempfile.mkdtemp())
        p = config._merge(config.DEFAULT_PROFILE, {})
        p["target_titles"] = ["IT Support Specialist"]
        config.save_profile(p)
        phone.save(config.home(), {"enabled": True, "password": phone.hash_password("a long passphrase"), "devices": []})
        from jobhunter import web
        cls.srv = web.QuietHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.srv.lan = True
        cls.host = f"127.0.0.1:{cls.srv.server_address[1]}"
        cls.srv.lan_host = cls.host
        cls.base = "http://" + cls.host
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, path, data=None, cookie="", headers=None):
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = f"{phone.COOKIE}={cookie}"
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        r = urllib.request.Request(self.base + path, data=body, headers=h, method="POST" if data is not None else "GET")
        try:
            with OPENER.open(r) as resp:
                return resp.status, resp.read().decode(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    def setUp(self):
        phone._FAILS.clear()

    def sign_in(self):
        code, _, h = self.req("/phone/login", {"password": "a long passphrase"})
        self.assertEqual(code, 303)
        return h["Set-Cookie"].split(";")[0].split("=", 1)[1]

    def test_sign_in_then_use(self):
        code, _, h = self.req("/")
        self.assertEqual((code, h["Location"]), (303, "/phone/login"))
        self.assertEqual(self.req("/phone/login")[0], 200)
        self.assertEqual(self.req("/", cookie="made-up")[0], 303)
        self.assertEqual(self.req("/phone/login", {"password": "nope nope"})[0], 401)
        tok = self.sign_in()
        code, page, _ = self.req("/", cookie=tok)
        self.assertEqual(code, 200)
        self.assertIn("Job Status", page)
        self.assertNotIn(tok, open(config.path("phone.json")).read())          # only a hash of it is kept
        # computer-only pages and actions
        for path in ("/settings", "/usajobs", "/backup/download", "/phone"):
            self.assertEqual(self.req(path, cookie=tok)[0], 403, path)
        self.assertEqual(self.req("/phone/off", {}, cookie=tok)[0], 403)
        self.assertEqual(self.req("/settings", {"first_name": "x"}, cookie=tok)[0], 403)
        self.assertEqual(self.req("/action", {"id": "x", "do": "fill"}, cookie=tok)[0], 403)
        # other sites and other host names can't use the cookie
        self.assertEqual(self.req("/action", {"id": "x", "do": "skipped"}, cookie=tok,
                                  headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("/", cookie=tok, headers={"Host": "evil.example"})[0], 400)
        # a new password signs every phone out
        d = phone.load(config.home())
        d["devices"] = []
        phone.save(config.home(), d)
        self.assertEqual(self.req("/", cookie=tok)[0], 303)

    def test_lockout_after_five_wrong_passwords(self):
        for _ in range(phone.MAX_FAILS):
            self.assertEqual(self.req("/phone/login", {"password": "wrong guess"})[0], 401)
        self.assertEqual(self.req("/phone/login", {"password": "a long passphrase"})[0], 429)


if __name__ == "__main__":
    unittest.main()
