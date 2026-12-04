"""Phone access: use Job Hunter from your phone over your home Wi-Fi.

Off by default. When you turn it on (Help > Use on my phone), Job Hunter also listens on this computer's
home-network address, on port 8766 (JOBHUNTER_PHONE_PORT), for example http://192.168.1.25:8766. The app on the
computer itself is unchanged (http://127.0.0.1:8765).

  - Only your home network: it listens on the computer's private address (192.168.x.x, 10.x.x.x or 172.16-31.x.x) and
    refuses to start on any other address. Nothing goes through the internet.
  - A password is asked the first time a phone opens it; the phone is then remembered with a cookie for a year.
    "Sign out all phones" or changing the password forgets every phone.
  - The password is stored only as a salted hash (PBKDF2), and remembered phones only as hashes of their
    cookies, in my-data/phone.json. phone.json is never put in backups.
  - Five wrong passwords lock the login for 15 minutes.
  - From a phone you can do everything except things that only make sense or are only safe on the computer:
    pre-fill (it opens a browser there), My profile and the setup walkthrough (they hold your API keys and
    resumes), uploading resumes, backup and restore, the USAJOBS key, the morning search schedule, the email
    digest settings and these Phone access settings.
The connection on your Wi-Fi isn't encrypted (plain http), like most home devices' settings pages, so only use it
on a network you trust, not on public Wi-Fi.
"""
import datetime as dt
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import socket
import threading
import time

FILE = "phone.json"
PORT = int(os.environ.get("JOBHUNTER_PHONE_PORT", "8766"))
COOKIE = "jh_phone"
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60
ITER = 200_000
PC_ONLY_GET = ("/backup/download", "/phone", "/settings", "/usajobs", "/welcome", "/setup")
PC_ONLY_POST = ("/upload", "/settings", "/resume/remove", "/backup/restore", "/usajobs", "/usajobs/test", "/morning",
                "/digest/test", "/digest/settings", "/phone/settings", "/phone/off", "/phone/on", "/phone/forget")

STATE = {"server": None, "thread": None, "ip": "", "error": ""}
_FAILS = []
_LOCK = threading.Lock()


# --------------------------------------------------------------------------- settings

def load(home):
    try:
        with open(os.path.join(home, FILE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d.setdefault("enabled", False)
    d.setdefault("devices", [])
    return d


def save(home, d):
    p = os.path.join(home, FILE)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(p + ".tmp", p)


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return {"salt": salt, "hash": hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), ITER).hex(),
            "iter": ITER}


def check_password(d, pw):
    p = d.get("password") or {}
    if not p.get("salt") or not p.get("hash"):
        return False
    got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(p["salt"]), int(p.get("iter") or ITER)).hex()
    return hmac.compare_digest(got, p["hash"])


def password_problem(pw):
    if len(pw) < 8:
        return "Use at least 8 characters."
    if pw.lower() in ("password", "12345678", "jobhunter", "job hunter"):
        return "Pick something harder to guess."
    return ""


def _token_hash(tok):
    return hashlib.sha256(tok.encode("utf-8")).hexdigest()


def new_device(home, user_agent):
    """Remember a phone. Returns the cookie value to give it."""
    d = load(home)
    tok = secrets.token_urlsafe(32)
    today = dt.date.today().isoformat()
    d["devices"] = (d.get("devices") or [])[-19:] + [{"id": _token_hash(tok), "name": describe(user_agent),
                                                      "added": today, "last": today}]
    save(home, d)
    return tok


def device_ok(home, cookie_header):
    tok = ""
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            tok = v
    if not tok:
        return False
    d = load(home)
    h = _token_hash(tok)
    for dev in d.get("devices") or []:
        if hmac.compare_digest(dev.get("id", ""), h):
            today = dt.date.today().isoformat()
            if dev.get("last") != today:
                dev["last"] = today
                try:
                    save(home, d)
                except OSError:
                    pass
            return True
    return False


def describe(ua):
    ua = ua or ""
    for pat, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Windows", "Windows PC"),
                      ("Macintosh", "Mac")):
        if pat in ua:
            return name
    return "Browser"


# --------------------------------------------------------------------------- login rate limit

def locked():
    now = time.time()
    with _LOCK:
        _FAILS[:] = [t for t in _FAILS if now - t < LOCK_SECONDS]
        return len(_FAILS) >= MAX_FAILS


def note_fail():
    with _LOCK:
        _FAILS.append(time.time())


# --------------------------------------------------------------------------- network

def is_private(ip):
    try:
        a, b = (int(x) for x in ip.split(".")[:2])
    except ValueError:
        return False
    return a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31)


def lan_ip():
    """This computer's address on the home network (no packets are sent; this only asks the system which address it
    would use)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.254.254.254", 1))
        ip = s.getsockname()[0]
    except OSError:
        ip = ""
    finally:
        s.close()
    if not is_private(ip):
        try:
            ip = next((a for a in socket.gethostbyname_ex(socket.gethostname())[2] if is_private(a)), "")
        except OSError:
            ip = ""
    return ip


def link():
    return f"http://{STATE['ip']}:{PORT}/" if STATE["server"] else ""


def running():
    return STATE["server"] is not None


def start(handler_cls, server_cls):
    """Listen on the home-network address. Returns an error message, or ''."""
    if STATE["server"]:
        return ""
    ip = lan_ip()
    if not ip:
        STATE["error"] = ("Couldn't find this computer's home-network address (192.168.x.x or similar). Is it connected to "
                          "your Wi-Fi or router?")
        return STATE["error"]
    try:
        srv = server_cls((ip, PORT), handler_cls)
    except OSError as e:
        STATE["error"] = f"Couldn't listen on {ip}:{PORT} ({e}). Another copy of Job Hunter may already be using it."
        return STATE["error"]
    srv.lan = True
    srv.lan_host = f"{ip}:{PORT}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    STATE.update(server=srv, thread=t, ip=ip, error="")
    return ""


def stop():
    srv = STATE["server"]
    if srv:
        srv.shutdown()
        srv.server_close()
    STATE.update(server=None, thread=None)


def autostart(home, handler_cls, server_cls):
    d = load(home)
    if d.get("enabled") and (d.get("password") or {}).get("hash"):
        err = start(handler_cls, server_cls)
        print(f"Phone access: {err}" if err else f"Phone access is on: {link()}")


# --------------------------------------------------------------------------- request checks (used by the handler)

def gate(handler, home, method, path):
    """For requests that came in over the home network. Returns None to carry on, or (code, body, headers)."""
    host = handler.headers.get("Host", "")
    if host != handler.server.lan_host:
        return 400, "Bad host", {}                      # blocks DNS-rebinding tricks
    if path in ("/phone/login",):
        return None
    if not device_ok(home, handler.headers.get("Cookie")):
        if method == "GET":
            return 303, "", {"Location": "/phone/login"}
        return 403, "Sign in first.", {}
    if (method == "GET" and path in PC_ONLY_GET) or (method == "POST" and (path in PC_ONLY_POST or path.startswith(("/phone/", "/welcome/")))):
        return 403, PC_ONLY_PAGE, {}
    return None


def origin_ok(handler, origin):
    """On the home-network server, a form may only post from the same address."""
    return bool(getattr(handler.server, "lan", False)) and origin.startswith(f"http://{handler.server.lan_host}")


PC_ONLY_PAGE = ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'><title>On your computer</title>"
                "<body style='font-family:system-ui,sans-serif;padding:16px'><h2>This one only works on your computer</h2>"
                "<p>Pre-fill, My profile, resume uploads, backup and restore, API keys, the morning search schedule, digest "
                "email settings and Phone access settings stay on the computer for safety. Everything else works here.</p>"
                "<p><a href='/'>Back to Jobs</a></p>")


def login_page(error="", locked_out=False):
    esc = html.escape
    msg = (f"<p class='err'>{esc(error)}</p>" if error else "")
    if locked_out:
        msg = "<p class='err'>Too many wrong passwords. Try again in 15 minutes.</p>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job Hunter sign in</title><style>
:root{{--bg:#f6f6f3;--card:#fff;--ink:#1f2321;--mute:#666;--acc:#2d6a4f;--line:#ddd;--rej:#c2453b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151615;--card:#1f201f;--ink:#e8e8e4;--mute:#a3a39d;--acc:#7cc4a0;--line:#3a3b39;--rej:#e0675c}}}}
body{{margin:0;padding:0 16px;background:var(--bg);color:var(--ink);font:16px system-ui,-apple-system,Segoe UI,sans-serif}}
.box{{max-width:380px;margin:12vh auto;padding:20px 16px;background:var(--card);border:1px solid var(--line);border-radius:12px}}
h1{{font-size:22px;margin:0 0 6px}}p{{color:var(--mute)}}input{{width:100%;box-sizing:border-box;font-size:17px;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink)}}
button{{margin-top:12px;width:100%;font-size:17px;padding:11px;border:0;border-radius:8px;background:var(--acc);color:var(--card)}}.err{{color:var(--rej)}}
</style></head><body><form class="box" method="post" action="/phone/login"><h1>Job Hunter</h1>
<p>Enter the phone password you set on your computer. This phone will be remembered.</p>{msg}
<input type="password" name="password" autocomplete="current-password" autofocus required aria-label="Password">
<button>Sign in</button></form></body></html>"""


# --------------------------------------------------------------------------- the settings page (PC only)

def page(home, qr_svg, flash=""):
    esc = html.escape
    d = load(home)
    has_pw = bool((d.get("password") or {}).get("hash"))
    on = running()
    flash_html = f'<p class="flash">{esc(flash)}</p>' if flash else ""
    status = (f"<p><b>On.</b> On your phone, connected to the same Wi-Fi, open:</p>"
              f"<p class='plink'><a href='{esc(link())}'>{esc(link())}</a></p>"
              f"<div class='pqr'>{qr_svg(link())}<p class='mute'>Or point your phone's camera at this code.</p></div>"
              if on else "<p><b>Off.</b> Job Hunter only answers on this computer.</p>")
    if d.get("enabled") and not on and STATE.get("error"):
        status += f"<p class='mute'>It's switched on but not running: {esc(STATE['error'])}</p>"
    pw_form = f"""<form method="post" action="/phone/{'on' if not on else 'settings'}" class="oform"><div class="ogrid">
<label class="ofld"><span>{'New phone password' if has_pw else 'Phone password'} <small class="mute">at least 8 characters;
{'leave blank to keep the current one' if has_pw else 'you type it once on each phone'}</small></span>
<input class="in" type="password" name="password" autocomplete="new-password"{'' if has_pw else ' required'}></label></div>
<div class="btns"><button class="p">{'Turn on phone access' if not on else 'Change password'}</button></div></form>"""
    off = ("<form method='post' action='/phone/off' class='btns'><button>Turn off phone access</button></form>" if on else "")
    devs = d.get("devices") or []
    dev_html = ("<ul>" + "".join(f"<li>{esc(x.get('name', 'Browser'))} <span class='mute'>· added {esc(x.get('added', ''))}"
                                 f" · last used {esc(x.get('last', ''))}</span></li>" for x in devs) + "</ul>"
                "<form method='post' action='/phone/forget' onsubmit=\"return confirm('Sign out every phone? They will need the password again.')\">"
                "<button>Sign out all phones</button></form>") if devs else "<p class='mute'>None yet.</p>"
    return f"""<h2>Use on my phone</h2>{flash_html}
<p class="mute">Open Job Hunter on your phone over your home Wi-Fi. Your jobs stay on this computer and nothing goes through the internet.</p>
<div class="card">{status}{pw_form}{off}</div>
<div class="card"><b>Remembered phones</b>{dev_html}</div>
<details class="card"><summary><b>The first time: the firewall</b></summary>
<p><b>Windows</b> may ask whether to let Python use the network. Tick <b>Private networks</b> only (not Public) and
click Allow. If you clicked Cancel by mistake, open Windows Security, Firewall and network protection, Allow an app
through firewall, and tick Private next to Python.</p>
<p><b>Mac</b> may ask whether to let Python accept incoming connections: click Allow. On Linux, if a firewall is on,
allow port {PORT} on your home network only.</p></details>
<details class="card"><summary><b>Good to know</b></summary><ul>
<li>This computer has to be on, with Job Hunter running.</li>
<li>Your phone must be on the same Wi-Fi. It won't work over mobile data, which keeps it off the internet.</li>
<li>Pre-fill, My profile, resume uploads, backup and restore and these settings only work on this computer.</li>
<li>The link can change if your router gives this computer a new address; this page always shows the current one.</li>
<li>Use it on your home network only, not on public Wi-Fi.</li></ul></details>"""


CSS = """.plink{font-size:20px;margin:4px 0 10px;overflow-wrap:anywhere}.pqr{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:8px}
.pqr svg{border:1px solid var(--line);border-radius:8px;max-width:100%;height:auto}
"""
