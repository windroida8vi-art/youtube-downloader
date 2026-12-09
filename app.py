"""
Home Server core (extensible).
Features live in plugins/*.py - drop a new file there, restart, and it appears on the home page.
Files starting with _ are ignored (see plugins/_example.py).
Settings: config.json (created on first run). Quiet by design: details go to private/server.log.
"""
import os, sys, shutil, json, uuid, time, socket, threading, importlib, webbrowser, html, logging
from logging.handlers import RotatingFileHandler
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlparse
from flask import (Flask, Blueprint, jsonify, Response, request, session, redirect, g,
                   abort, send_file, has_request_context)
from werkzeug.exceptions import HTTPException
from users import Store, ADMIN_NAME, is_admin
from sites import default_hosts
import help_page

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
CONFIG_FILE = BASE / "config.json"
IN_DOCKER = os.environ.get("HS_DOCKER") == "1"
EXIT_FATAL = 3            # start.bat does not restart on this code (port busy, bad setup)

DEFAULT_CONFIG = {
    "host": "0.0.0.0",            # 127.0.0.1 = only this PC, 0.0.0.0 = whole home network
    "port": 8083,
    "open_browser": True,
    "data_dir": "data",
    "disabled_plugins": [],
    # --- safety / stability ---
    "allowed_hosts": default_hosts(),   # see sites.py; [] = any public site
    "max_parallel_downloads": 2,   # at the same time on the whole server
    "max_file_mb": 4096,           # one file bigger than this is refused
    "max_user_gb": 10,             # each user's folder limit
    "retention_days": 10,          # normal users: downloaded files are deleted after this many days (0 = keep forever)
    "unlimited_users": [],         # usernames with no size limit, no folder limit, files never expire (admin always is)
    "max_playlist_items": 50,      # playlist download: videos per playlist (normal users)
    "max_playlist_items_unlimited": 300,
    "max_queue_per_user": 20,      # links waiting in one user's queue
    "threads": 16,
    "cookies_from_browser": "firefox",  # reads YouTube login cookies from Firefox (None = off)
    "remote_components": ["ejs:github"],   # yt-dlp JS challenge solver; [] to disable
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text("utf-8")))
        except Exception as e:
            print("config.json is broken, using defaults:", e)
    elif not IN_DOCKER:
        try:
            CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2), "utf-8")
        except OSError:
            pass
    env = os.environ                      # Docker / advanced: HS_HOST, HS_PORT, HS_OPEN_BROWSER, HS_DATA_DIR
    if env.get("HS_HOST"):
        cfg["host"] = env["HS_HOST"]
    if env.get("HS_PORT"):
        cfg["port"] = int(env["HS_PORT"])
    if env.get("HS_OPEN_BROWSER") is not None:
        cfg["open_browser"] = env["HS_OPEN_BROWSER"] == "1"
    if env.get("HS_DATA_DIR"):
        cfg["data_dir"] = env["HS_DATA_DIR"]
    return cfg


def setup_logging(private_dir):
    """Nothing noisy on the console; warnings and errors go to private/server.log."""
    private_dir.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(private_dir / "server.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    fh.setLevel(logging.WARNING)
    for name in ("werkzeug", "waitress", "waitress.queue", "yt_dlp"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.setLevel(logging.ERROR)
        lg.addHandler(fh)
        lg.propagate = False
    return fh


def fmt_ver(p):
    try:
        return int(p.stat().st_mtime)
    except OSError:
        return 0


DEFAULT_LINKS = {
    "support": {"title": "حمایت مالی", "url": "https://reymit.ir/windroida"},
    "social": [
        {"key": "youtube", "title": "یوتوب", "url": "https://www.youtube.com/@windroida", "handle": "@windroida"},
        {"key": "instagram", "title": "اینستاگرام", "url": "https://www.instagram.com/windroida", "handle": "@windroida"},
        {"key": "telegram", "title": "تلگرام", "url": "https://t.me/windroida", "handle": "@windroida"},
    ],
}
LINKS = {}                                   # filled from config.json "links" in create_app()
_EMOJI = {"support": "💖", "youtube": "▶️", "instagram": "📸", "telegram": "✈️"}


def _link_icon(key):
    for ext in ("svg", "png", "webp", "jpg"):
        if (BASE / "static" / "icons" / f"{key}.{ext}").exists():
            return f'<img src="/static/icons/{html.escape(key)}.{ext}" alt="" width="52" height="52" loading="lazy">'
    return _EMOJI.get(key, "🔗")


def _safe_url(u):
    u = str(u or "").strip()
    return u if u.lower().startswith(("https://", "http://")) else ""


def links_block(full=True):
    """Support link + social links as glass cards (full) or a slim chip row (footer)."""
    e = html.escape
    sup = LINKS.get("support") or {}
    soc = [s for s in (LINKS.get("social") or []) if _safe_url(s.get("url"))]
    su = _safe_url(sup.get("url"))
    if not su and not soc:
        return ""
    if not full:
        chips = ""
        if su:
            chips += f'<a class="chip" href="{e(su)}" target="_blank" rel="noopener noreferrer">{_link_icon("support")} {e(sup.get("title", "حمایت"))}</a>'
        for s in soc:
            chips += (f'<a class="chip" href="{e(_safe_url(s["url"]))}" target="_blank" rel="noopener noreferrer" '
                      f'title="{e(s.get("title", ""))}">{_link_icon(s.get("key", ""))}<span class="lbl"> {e(s.get("title", ""))}</span></a>')
        return f'<footer class="foot">{chips}</footer>'
    out = '<h3 class="sec">💖 حمایت و ارتباط</h3>'
    if su:
        out += (f'<a class="support" href="{e(su)}" target="_blank" rel="noopener noreferrer">'
                f'<span class="sico">{_link_icon("support")}</span>'
                f'<span><b>{e(sup.get("title", "حمایت مالی"))}</b>'
                '<small>اگر این سایت به کارت اومد، با یک حمایت کوچک به ادامه‌ی ساخت این پروژه‌ها کمک کن ✨</small></span></a>')
    if soc:
        out += '<div class="socials">' + "".join(
            f'<a class="soc" href="{e(_safe_url(s["url"]))}" target="_blank" rel="noopener noreferrer">'
            f'<span class="sico">{_link_icon(s.get("key", ""))}</span><b>{e(s.get("title", ""))}</b>'
            f'<small dir="ltr">{e(s.get("handle", ""))}</small></a>' for s in soc) + '</div>'
    return out


def render(title, body, script="", nav=True, sub="", footer=True):
    bar = ""
    if nav:
        u = getattr(g, "user", None) if has_request_context() else None
        bar = '<nav class="topbar"><a class="chip" href="/">🏠 خانه</a>'
        if is_admin(u):
            bar += '<a class="chip" href="/admin" title="مدیریت">👑<span class="lbl"> مدیریت</span></a>'
        bar += '<a class="chip" href="/help" title="راهنما">❓<span class="lbl"> راهنما</span></a>'
        bar += '<span class="sp"></span>'
        if u:
            bar += (f'<span class="chip who">👤 {html.escape(u)}</span>'
                    '<form method="post" action="/logout"><button class="chip" type="submit">خروج</button></form>')
        bar += '</nav>'
    head = f'<h1>{html.escape(title)}</h1>' + (f'<p class="sub">{html.escape(sub)}</p>' if sub else '')
    v = fmt_ver(BASE / "static" / "style.css")
    return ('<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<meta name="theme-color" content="#0b0c14"><meta name="referrer" content="no-referrer">'
            '<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/static/apple-touch-icon.png">'
            '<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes">'
            f'<title>{html.escape(title)}</title><link rel="stylesheet" href="/static/style.css?v={v}"></head><body>'
            '<div class="bg"></div><div class="veil"></div>'
            + bar + (head if nav else '') + body + (links_block(False) if nav and footer else '')
            + '<script>' + CORE_JS + '</script><script>' + script + '</script></body></html>')


CORE_JS = """
try{if('serviceWorker' in navigator&&(location.protocol==='https:'||location.hostname==='localhost'||location.hostname==='127.0.0.1'))
  navigator.serviceWorker.register('/sw.js').catch(function(){});}catch(e){}
async function pollJob(id,cb){
  let fails=0;
  while(true){
    let j;
    try{ j=await (await fetch('/api/job/'+id,{cache:'no-store'})).json(); fails=0; }
    catch(e){ if(++fails<5){await new Promise(r=>setTimeout(r,1500));continue;}
              cb({status:'error',error:'ارتباط با سرور قطع شد'}); return; }
    cb(j);
    if(j.status=='done'||j.status=='error') return;
    await new Promise(r=>setTimeout(r,1000));
  }
}
"""


class Jobs:
    """Background jobs. fn(job, *args): update job['percent'], job['message'], job['result'];
    keys starting with _ stay private (not sent to the browser)."""
    def __init__(self):
        self._d, self._lock = {}, threading.Lock()

    def start(self, fn, *args, **kw):
        jid = uuid.uuid4().hex[:12]
        job = {"status": "running", "percent": 0, "message": "", "result": {}, "_t": time.time(),
               "_user": getattr(g, "user", None) if has_request_context() else None}
        with self._lock:
            for k in [k for k, v in self._d.items()
                      if v["status"] != "running" and time.time() - v["_t"] > 6 * 3600]:
                del self._d[k]
            self._d[jid] = job

        def runner():
            try:
                fn(job, *args, **kw)
                if job["status"] == "running":
                    job["status"] = "done"
            except Exception as e:
                logging.getLogger("jobs").warning("job failed: %s", e)
                job["status"] = "error"
                job["error"] = str(e)[:300]
        threading.Thread(target=runner, daemon=True).start()
        return jid

    def get(self, jid):
        return self._d.get(jid)

    def public(self, jid):
        j = self._d.get(jid)
        return None if j is None else {k: v for k, v in j.items() if not k.startswith("_")}


class Ctx:
    """Handed to every plugin's register(ctx)."""
    def __init__(self, app, config, store):
        self.app, self.config, self.jobs, self.render = app, config, Jobs(), render
        self.base_dir, self.store = BASE, store
        self.private_dir = BASE / "private"
        self.in_docker = IN_DOCKER
        self._current, self._blueprints = None, []

    def is_unlimited(self):
        """True for accounts without size/quota/expiry limits (config: unlimited_users + the admin)."""
        return self.store.is_unlimited(self.user())

    def user(self):
        return getattr(g, "user", None)

    def is_admin(self):
        return is_admin(self.user())

    def user_dir(self):
        """data/<username>/ of the logged-in user (created if missing)."""
        return self.store.user_dir(self.user())

    def blueprint(self):
        """Blueprint mounted at /<plugin file name>/ automatically."""
        bp = Blueprint("plugin_" + self._current, "plugins." + self._current,
                       url_prefix="/" + self._current)
        self._blueprints.append(bp)
        return bp


PLUGINS = []


def load_plugins(ctx):
    for f in sorted((BASE / "plugins").glob("*.py")):
        name = f.stem
        if name.startswith("_") or name == "api" or name in ctx.config["disabled_plugins"]:
            continue
        info = {"name": name, "title": name, "icon": "🧩", "desc": "", "ok": False, "error": ""}
        ctx._current, ctx._blueprints = name, []
        try:
            mod = importlib.import_module("plugins." + name)
            meta = getattr(mod, "META", {})
            info.update({k: meta[k] for k in ("title", "icon", "desc") if k in meta})
            mod.register(ctx)
            for bp in ctx._blueprints:
                ctx.app.register_blueprint(bp)
            info["ok"] = True
        except Exception as e:
            info["error"] = f"{type(e).__name__}: {e}"
            ctx.app.logger.exception("plugin %s failed to load", name)
        PLUGINS.append(info)


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


class Limiter:
    """Allows `limit` hits per `window` seconds per key; then blocks until the oldest hit expires."""
    def __init__(self, limit, window):
        self.limit, self.window, self.d, self.lock = limit, window, {}, threading.Lock()

    def _recent(self, key, now):
        v = [t for t in self.d.get(key, []) if now - t < self.window]
        if v:
            self.d[key] = v
        else:
            self.d.pop(key, None)
        return v

    def wait(self, key):
        with self.lock:
            now = time.time()
            if len(self.d) > 5000:
                for k in list(self.d):
                    self._recent(k, now)
            v = self._recent(key, now)
            return int(v[0] + self.window - now) + 1 if len(v) >= self.limit else 0

    def hit(self, key):
        with self.lock:
            now = time.time()
            v = self._recent(key, now)
            v.append(now)
            self.d[key] = v

    def clear(self, key):
        with self.lock:
            self.d.pop(key, None)


def csv_safe(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v      # no Excel formula injection


def card(href, icon, title, desc, cls=""):
    e = html.escape
    return (f'<a class="card {cls}" href="{e(href)}"><span class="ico">{icon}</span>'
            f'<span><b>{e(title)}</b><small>{e(desc)}</small></span></a>')


def admin_tabs(active):
    items = [("users", "/admin", "👥 کاربران"), ("sheet", "/admin/datasheet", "📊 دیتاشیت"),
             ("system", "/admin/system", "🖥 سیستم")]
    return '<div class="tabs">' + "".join(
        f'<a href="{h}" class="{"on" if k == active else ""}">{t}</a>' for k, h, t in items) + '</div>'


def auth_form(kind, err="", can_signup=True):
    e = html.escape
    signup = kind == "signup"
    body = '<div class="authwrap"><div class="logo">▶️</div>'
    body += f'<h1>{"ساخت حساب" if signup else "خوش آمدی"}</h1>'
    body += '<div class="panel"><form method="post" autocomplete="on">'
    if err:
        body += f'<div class="box bad">{e(err)}</div>'
    body += ('<label for="u">نام کاربری</label>'
             '<input id="u" name="username" dir="ltr" required minlength="3" maxlength="24" '
             'autocomplete="username" autocapitalize="none" spellcheck="false">'
             '<label for="p">رمز عبور</label>'
             f'<input id="p" name="password" type="password" dir="ltr" required '
             f'autocomplete="{"new-password" if signup else "current-password"}">')
    if signup:
        body += ('<label for="p2">تکرار رمز</label>'
                 '<input id="p2" name="password2" type="password" dir="ltr" required autocomplete="new-password">')
    body += f'<button type="submit">{"✅ ثبت نام" if signup else "🔑 ورود"}</button></form></div>'
    if signup:
        body += '<a class="cardlink" href="/login">حساب دارم، ورود</a>'
    elif can_signup:
        body += '<a class="cardlink" href="/signup">حساب ندارم، ثبت نام</a>'
    body += '</div>'
    return render("ثبت نام" if signup else "ورود", body, nav=False)


def create_app(config=None):
    config = config or load_config()
    LINKS.clear()
    LINKS.update(config.get("links") or DEFAULT_LINKS)
    data_dir = Path(config["data_dir"])
    if not data_dir.is_absolute():
        data_dir = BASE / data_dir
    store = Store(data_dir, BASE / "private")
    store.configure(config.get("retention_days", 0), config.get("unlimited_users", []))
    store.cleanup_temp()
    app = Flask(__name__, static_folder=str(BASE / "static"), static_url_path="/static")
    fh = setup_logging(BASE / "private")
    app.logger.handlers.clear()
    app.logger.addHandler(fh)
    app.logger.propagate = False
    app.store = store
    app.secret_key = store.secret_key()
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_NAME="ytdl_%s" % config.get("port", 8083),   # other local apps can't overwrite it
                      SESSION_REFRESH_EACH_REQUEST=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=90),
                      MAX_CONTENT_LENGTH=1024 * 1024)
    ctx = Ctx(app, config, store)
    login_ip, login_user, signup_ip = Limiter(30, 300), Limiter(6, 300), Limiter(5, 3600)
    e = html.escape
    PUBLIC = ("login", "signup", "health", "static", "manifest", "service_worker")

    @app.before_request
    def gate():
        # block cross-site POSTs (CSRF) on top of SameSite cookies
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            site = request.headers.get("Sec-Fetch-Site")          # sent by all modern browsers
            o = request.headers.get("Origin")
            if site is not None:
                bad = site not in ("same-origin", "none")
            else:                                                  # old browsers: compare Origin ("null" = privacy mode)
                bad = bool(o) and o != "null" and urlparse(o).netloc != request.host
            if bad:
                return fail_page(403, "درخواست از مبدأ نامعتبر بود")
        g.user = store.canonical(session.get("u"))     # None if not logged in / account gone
        if g.user and session.get("v") != store.pw_stamp(g.user):   # password changed / account recreated
            session.clear()
            g.user = None
        if request.endpoint in PUBLIC:
            return
        if not g.user:
            if request.method == "GET" and "text/html" in request.headers.get("Accept", ""):
                nxt = request.full_path.rstrip("?")
                return redirect("/login" + ("?next=" + quote(nxt, safe="") if nxt not in ("", "/") else ""))
            return jsonify(status="error", error="لطفاً وارد شوید"), 401

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        r.headers["Content-Security-Policy"] = (
            "default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; media-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if request.endpoint == "static":
            r.headers["Cache-Control"] = "public, max-age=86400"
        else:
            r.headers["Cache-Control"] = "no-store"
        return r

    def wants_html():
        return "text/html" in request.headers.get("Accept", "")

    def fail_page(code, msg):
        if wants_html():
            return render("خطا", f'<div class="panel"><div class="box bad">{e(msg)}</div>'
                                 '<a class="cardlink" href="/">🏠 برگشت به خانه</a></div>'), code
        return jsonify(status="error", error=msg), code

    @app.errorhandler(403)
    def forbidden(_):
        return fail_page(403, "این بخش فقط مخصوص مدیر است")

    @app.errorhandler(404)
    def notfound(_):
        return fail_page(404, "پیدا نشد")

    @app.errorhandler(413)
    def toolarge(_):
        return fail_page(413, "درخواست خیلی بزرگ است")

    @app.errorhandler(Exception)
    def crash(ex):
        if isinstance(ex, HTTPException):
            return fail_page(ex.code or 500, ex.description or "خطا")
        app.logger.exception("unhandled error on %s", request.path)
        return fail_page(500, "مشکلی پیش آمد. دوباره امتحان کن.")

    def safe_next(n):
        """Where to go after login: only a path on this site (the share-target link survives the login page)."""
        n = n or ""
        if n.startswith("/") and not n.startswith("//") and "\\" not in n and "\n" not in n and "\r" not in n:
            return n
        return "/"

    # ---------- PWA: install on the phone + "Share -> this site" ----------
    @app.route("/manifest.webmanifest")
    def manifest():
        m = {"name": "دانلودر خانه", "short_name": "دانلودر", "start_url": "/", "scope": "/", "display": "standalone",
             "dir": "rtl", "lang": "fa", "background_color": "#0b0c14", "theme_color": "#0b0c14",
             "icons": [{"src": "/static/pwa-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                       {"src": "/static/pwa-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
             "share_target": {"action": "/youtube/", "method": "GET",
                              "params": {"title": "title", "text": "text", "url": "url"}}}
        r = Response(json.dumps(m, ensure_ascii=False), mimetype="application/manifest+json")
        return r

    @app.route("/sw.js")
    def service_worker():
        # nothing is cached (every page is private and live); the worker only makes the site installable
        r = Response("self.addEventListener('install',function(){self.skipWaiting()});"
                     "self.addEventListener('activate',function(e){e.waitUntil(self.clients.claim())});"
                     "self.addEventListener('fetch',function(){});", mimetype="application/javascript")
        r.headers["Service-Worker-Allowed"] = "/"
        return r

    # ---------- login / signup / logout ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect("/")
        err = ""
        if request.method == "POST":
            ip = request.remote_addr or "?"
            name = request.form.get("username", "").strip()
            ku = f"{ip}|{name.lower()}"
            w = max(login_ip.wait(ip), login_user.wait(ku))
            if w:
                err = f"تلاش اشتباه زیاد بود. {w} ثانیه صبر کنید"
            else:
                ok = store.verify(name, request.form.get("password", ""))
                if ok:
                    login_user.clear(ku)
                    session.clear()
                    session["u"] = ok
                    session["v"] = store.pw_stamp(ok)
                    session.permanent = True
                    return redirect(safe_next(request.args.get("next")))
                login_ip.hit(ip)
                login_user.hit(ku)
                err = "نام کاربری یا رمز اشتباه است"
        return auth_form("login", err, store.signup_open())

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        if g.user:
            return redirect("/")
        if not store.signup_open():
            return render("ثبت نام", '<div class="authwrap"><div class="panel"><div class="box bad">ثبت نام فعلاً بسته است</div>'
                          '<a class="cardlink" href="/login">🔑 ورود</a></div></div>', nav=False), 403
        err = ""
        if request.method == "POST":
            ip = request.remote_addr or "?"
            w = signup_ip.wait(ip)
            f = request.form
            if w:
                err = "ثبت نام زیاد بود. کمی بعد دوباره امتحان کن"
            elif f.get("password", "") != f.get("password2", ""):
                err = "دو رمز یکی نیستند"
            else:
                signup_ip.hit(ip)
                ok, msg = store.create_user(f.get("username", "").strip(), f.get("password", ""))
                if ok:
                    session.clear()
                    session["u"] = msg
                    session["v"] = store.pw_stamp(msg)
                    session.permanent = True
                    return redirect("/")
                err = msg
        return auth_form("signup", err)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect("/login")

    # ---------- home ----------
    @app.route("/")
    def home():
        tools = "".join(card(f"/{p['name']}/", p["icon"], p["title"], p["desc"]) for p in PLUGINS if p["ok"])
        body = '<h3 class="sec">ابزارها</h3><div class="grid">' + (tools or '<div class="panel empty">هیچ افزونه‌ای نیست</div>') + '</div>'
        body += links_block(True)
        body += '<h3 class="sec">کمک</h3><div class="grid">' + card("/help", "❓", "راهنما", "طرز کار، سایت‌های پشتیبانی‌شده و حل مشکل‌ها") + '</div>'
        if is_admin(g.user):
            body += '<h3 class="sec">مدیریت</h3><div class="grid">'
            body += card("/admin", "👑", "پنل مدیریت", "کاربران، ثبت نام و دانلودهای هر کدام")
            body += card("/admin/datasheet", "📊", "دیتاشیت", "جدول کاربران و همه دانلودها + CSV")
            body += '</div>'
            body += "".join(f'<div class="err">⚠ {e(p["name"])}: {e(p["error"])}</div>' for p in PLUGINS if not p["ok"])
        return render("سرور خانه", body, sub=f"سلام {g.user} 👋", footer=False)

    @app.route("/help")
    def help_():
        return render("راهنما", help_page.build(config, store, g.user, is_admin(g.user)),
                      sub="دانلود، پلیر و حل مشکل‌ها")

    # ---------- admin only ----------
    def need_admin():
        if not is_admin(g.user):
            abort(403)

    @app.route("/admin/signup-toggle", methods=["POST"])
    def signup_toggle():
        need_admin()
        store.set_signup_open(not store.signup_open())
        return redirect("/admin")

    @app.route("/admin")
    def admin():
        need_admin()
        rows = store.list_users()
        nu, nd = store.totals()
        opened = store.signup_open()
        body = admin_tabs("users")
        body += (f'<div class="stats"><div class="stat"><b>{nu}</b><span>کاربر</span></div>'
                 f'<div class="stat"><b>{nd}</b><span>دانلود</span></div></div>')
        body += ('<div class="panel switch-row"><div><h2>📝 ثبت نام</h2>'
                 f'<span class="pill {"on" if opened else "off"}">{"باز است" if opened else "بسته است"}</span></div>'
                 '<form method="post" action="/admin/signup-toggle">'
                 f'<button type="submit" class="ghost">{"⛔ بستن" if opened else "✅ باز کردن"}</button></form></div>')
        body += f'<div class="panel"><h2>👥 کاربران ({len(rows)})</h2>'
        body += "".join(
            f'<a class="urow" href="/admin/user/{quote(r["username"])}"><span>👤</span>'
            f'<span>{e(r["username"])}{" 👑" if is_admin(r["username"]) else ""}<small>{e(r["created"])}</small></span>'
            f'<span class="n">{r["n"]} دانلود</span></a>' for r in rows)
        return render("پنل مدیریت", body + "</div>")

    def flash_box():
        m = request.args.get("m", "")
        return f'<div class="box ok">{e(m[:200])}</div>' if m else ""

    def back(to, msg):
        return redirect(f"{to}?m={quote(msg)}")

    @app.route("/admin/datasheet")
    def datasheet():
        need_admin()
        users = store.list_users()
        dls = store.all_downloads()
        body = admin_tabs("sheet") + flash_box()
        body += '<div class="panel"><input id="q" placeholder="🔎 جستجو..." oninput="flt()">'
        body += '<a class="btn ghost" href="/admin/datasheet.csv">⬇ خروجی CSV دانلودها</a></div>'
        body += f'<div class="panel"><h2>👥 کاربران ({len(users)})</h2><div class="scroll"><table id="t1">'
        body += '<tr><th>کاربر</th><th>تاریخ ثبت</th><th>دانلود</th><th>فایل</th><th>عملیات</th></tr>'
        for r in users:
            nm = r["username"]
            nf = len(store.list_files(nm, 100000))
            if is_admin(nm):
                act = "—"
            else:
                act = (f'<form method="post" action="/admin/user/{quote(nm)}/delete" '
                       f'onsubmit="return confirm(\'کاربر و همه فایل‌ها و تاریخچه‌اش پاک شود؟\')">'
                       f'<button class="ghost" type="submit" aria-label="حذف کاربر {e(nm)}">🗑 حذف</button></form>')
            body += (f'<tr><td><a href="/admin/user/{quote(nm)}">{e(nm)}'
                     f'{" 👑" if is_admin(nm) else ""}</a></td><td>{e(r["created"])}</td>'
                     f'<td>{r["n"]}</td><td>{nf}</td><td>{act}</td></tr>')
        body += '</table></div></div>'
        body += f'<div class="panel"><h2>📥 همه دانلودها ({len(dls)})</h2><div class="scroll"><table id="t2">'
        body += '<tr><th>کاربر</th><th>زمان</th><th>کیفیت</th><th>فایل</th><th>لینک</th><th>عملیات</th></tr>'
        for d in dls:
            body += (f'<tr><td>{e(d["username"])}</td><td>{e(d["created"])}</td><td>{e(d["quality"] or "")}</td>'
                     f'<td>{e(d["filename"] or "")}</td><td dir="ltr">{e(d["url"] or "")}</td>'
                     f'<td><form method="post" action="/admin/download/{d["id"]}/delete" '
                     f'onsubmit="return confirm(\'این دانلود و فایلش پاک شود؟\')">'
                     f'<button class="ghost" type="submit" aria-label="حذف این دانلود">🗑</button></form></td></tr>')
        body += '</table></div></div>'
        js = ("function flt(){var v=document.getElementById('q').value.toLowerCase();"
              "document.querySelectorAll('#t1 tr,#t2 tr').forEach(function(r){"
              "if(r.rowIndex==0)return;r.style.display=r.innerText.toLowerCase().indexOf(v)<0?'none':'';});}")
        return render("دیتاشیت", body, js)

    # ---------- system tab: disk, running downloads, live settings, log ----------
    SETTINGS = [  # key, label, kind, min, max, hint
        ("retention_days", "پاک شدن خودکار فایل‌ها (روز)", "int", 0, 3650, "۰ = هیچ‌وقت. فقط برای کاربران عادی"),
        ("max_file_mb", "حداکثر حجم هر فایل (مگابایت)", "int", 1, 1048576, "کاربران عادی"),
        ("max_user_gb", "فضای هر کاربر (گیگابایت)", "int", 1, 100000, "کاربران عادی"),
        ("max_playlist_items", "حداکثر ویدیو در یک پلی‌لیست", "int", 1, 2000, "کاربران عادی"),
        ("max_playlist_items_unlimited", "حداکثر ویدیو در پلی‌لیست (حساب‌های نامحدود)", "int", 1, 5000, ""),
        ("max_queue_per_user", "حداکثر لینک همزمان در صف هر کاربر", "int", 1, 200, ""),
        ("unlimited_users", "حساب‌های نامحدود (با ویرگول جدا کن)", "list", 0, 0, "مدیر همیشه نامحدود است"),
        ("instagram_all_items", "اینستاگرام: همه‌ی ویدیوهای پست چندتایی", "bool", 0, 0, ""),
    ]
    SETTING_DEFAULTS = {"retention_days": 10, "max_file_mb": 4096, "max_user_gb": 10, "max_playlist_items": 50,
                        "max_playlist_items_unlimited": 300, "max_queue_per_user": 20,
                        "unlimited_users": [], "instagram_all_items": False}

    def fmt_bytes(n):
        for u, d in (("GB", 1024 ** 3), ("MB", 1024 ** 2)):
            if n >= d:
                return f"{n / d:.2f} {u}"
        return f"{max(0, n) // 1024} KB"

    @app.route("/admin/system")
    def admin_system():
        need_admin()
        body = admin_tabs("system") + flash_box()
        try:
            du = shutil.disk_usage(store.dir)
            total_txt = (f'<div class="stats"><div class="stat"><b dir="ltr">{fmt_bytes(du.free)}</b><span>فضای آزاد دیسک</span></div>'
                         f'<div class="stat"><b dir="ltr">{fmt_bytes(du.total)}</b><span>کل دیسک</span></div></div>')
        except OSError:
            total_txt = ""
        rows, used = [], 0
        for r in store.list_users():
            try:
                b = store.usage_bytes(r["username"])
            except (OSError, ValueError):
                b = 0
            used += b
            rows.append((b, r["username"]))
        rows.sort(reverse=True)
        body += total_txt + f'<div class="panel"><h2>💾 فضای کاربران <small dir="ltr">({fmt_bytes(used)})</small></h2>'
        mx = max([b for b, _ in rows] + [1])
        for b, nm in rows:
            body += (f'<div class="urow"><span>👤</span><span>{e(nm)}<small dir="ltr">{fmt_bytes(b)}</small>'
                     f'<span class="usebar"><i style="width:{max(1, int(b * 100 / mx)) if b else 0}%"></i></span></span></div>')
        body += '</div>'
        body += ('<div class="panel"><h2>⏬ دانلودهای در حال اجرا</h2><div id="aj" class="small">...</div></div>')
        vals = {k: config.get(k, SETTING_DEFAULTS[k]) for k, *_ in SETTINGS}
        body += '<div class="panel"><h2>⚙ تنظیمات (بدون ری‌استارت اعمال می‌شود)</h2><form method="post" action="/admin/system/settings">'
        for k, label, kind, lo, hi, hint in SETTINGS:
            if kind == "bool":
                body += (f'<label class="chk"><input type="checkbox" name="{k}" {"checked" if vals[k] else ""}>'
                         f'<span>{e(label)}</span></label>')
                continue
            v = ", ".join(vals[k]) if kind == "list" else vals[k]
            body += (f'<label for="s_{k}">{e(label)}</label><input id="s_{k}" name="{k}" dir="ltr" '
                     + ('' if kind == "list" else f'type="number" min="{lo}" max="{hi}" ') + f'value="{e(str(v))}">'
                     + (f'<div class="note">{e(hint)}</div>' if hint else ''))
        body += ('<button type="submit">💾 ذخیره</button></form>'
                 '<div class="note">تعداد دانلود همزمان کل سرور (max_parallel_downloads) و لیست سایت‌ها را باید در config.json عوض کنی و سرور را دوباره اجرا کنی.</div></div>')
        lines = []
        try:
            with open(BASE / "private" / "server.log", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-100:]
        except OSError:
            pass
        body += ('<div class="panel"><h2>📜 لاگ سرور (۱۰۰ خط آخر)</h2>'
                 f'<pre class="logbox" dir="ltr">{e("".join(lines)) or "خالی است — مشکلی ثبت نشده 👍"}</pre></div>')
        script = """
function esc(s){return String(s).replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]))}
async function tick(){
  let j=[];try{j=await (await fetch('/admin/system/jobs',{cache:'no-store'})).json()}catch(e){}
  const d=document.getElementById('aj');d.textContent='';
  if(!j.length){d.textContent='الان دانلودی در حال اجرا نیست';return}
  j.forEach(x=>{const r=document.createElement('div');r.className='frow';
    const t=document.createElement('span');t.style.flex='1';t.style.minWidth='0';t.style.wordBreak='break-all';
    t.textContent='👤 '+x.user+' — '+(x.msg||'')+' '+(x.queued?'':x.percent+'%')+'\n'+x.src;t.style.whiteSpace='pre-wrap';
    r.appendChild(t);
    if(x.cancel){const b=document.createElement('button');b.type='button';b.className='ghost icon';b.textContent='⛔';b.title='لغو';
      b.onclick=async()=>{b.disabled=true;await fetch('/admin/system/cancel/'+x.id,{method:'POST'});tick()};r.appendChild(b)}
    d.appendChild(r)});
}
tick();setInterval(tick,2500);
"""
        return render("سیستم", body, script, sub="دیسک، دانلودهای فعال، تنظیمات و لاگ")

    @app.route("/admin/system/jobs")
    def admin_system_jobs():
        need_admin()
        out = []
        for jid, j in list(ctx.jobs._d.items()):
            if j.get("status") == "running":
                out.append({"id": jid, "user": j.get("_user") or "-", "msg": j.get("message", ""),
                            "percent": j.get("percent", 0), "queued": bool(j.get("queued")),
                            "src": j.get("src", "") if j.get("_kind") == "dl" else "(آپدیت موتور)",
                            "cancel": j.get("_kind") == "dl"})
        return jsonify(out)

    @app.route("/admin/system/cancel/<jid>", methods=["POST"])
    def admin_system_cancel(jid):
        need_admin()
        j = ctx.jobs.get(jid)
        if not j or j.get("_kind") != "dl":
            return jsonify(ok=False), 404
        if j.get("status") == "running":
            j["_cancelled"] = True
        return jsonify(ok=True)

    @app.route("/admin/system/settings", methods=["POST"])
    def admin_system_settings():
        need_admin()
        f, new = request.form, {}
        for k, label, kind, lo, hi, _ in SETTINGS:
            if kind == "bool":
                new[k] = k in f
            elif kind == "list":
                new[k] = [x.strip() for x in f.get(k, "").replace("\n", ",").split(",") if x.strip()][:200]
            else:
                try:
                    v = int(f.get(k, ""))
                except ValueError:
                    return back("/admin/system", f"«{label}» باید عدد باشد")
                if not lo <= v <= hi:
                    return back("/admin/system", f"«{label}» باید بین {lo} و {hi} باشد")
                new[k] = v
        config.update(new)                                    # live: the downloader reads these on every use
        store.configure(config.get("retention_days", 0), config.get("unlimited_users", []))
        saved = True
        try:                                                  # and remember them for the next start
            raw = json.loads(CONFIG_FILE.read_text("utf-8")) if CONFIG_FILE.exists() else {}
            raw.update(new)
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, CONFIG_FILE)
        except (OSError, ValueError):
            saved = False
        return back("/admin/system", "ذخیره شد" if saved else "اعمال شد ولی در config.json ذخیره نشد (فقط تا ری‌استارت می‌ماند)")

    @app.route("/admin/user/<name>/delete", methods=["POST"])
    def admin_user_delete(name):
        need_admin()
        ok, msg = store.delete_user(name)
        return back("/admin/datasheet", f"کاربر {msg} پاک شد" if ok else msg)

    @app.route("/admin/user/<name>/password", methods=["POST"])
    def admin_user_password(name):
        need_admin()
        name = store.canonical(name) or abort(404)
        ok, msg = store.set_password(name, request.form.get("password", ""))
        return back("/admin/user/" + quote(name), "رمز عوض شد (کاربر از همه‌ی دستگاه‌ها خارج شد)" if ok else msg)

    @app.route("/admin/download/<int:did>/delete", methods=["POST"])
    def admin_download_delete(did):
        need_admin()
        ok = store.delete_download_admin(did)
        return back("/admin/datasheet", "دانلود پاک شد" if ok else "پیدا نشد")

    @app.route("/admin/datasheet.csv")
    def datasheet_csv():
        need_admin()
        import csv, io
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["username", "created", "quality", "filename", "url"])
        for d in store.all_downloads():
            w.writerow([csv_safe(d[k]) for k in ("username", "created", "quality", "filename", "url")])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=datasheet.csv"})

    @app.route("/admin/user/<name>")
    def admin_user(name):
        need_admin()
        name = store.canonical(name) or abort(404)
        dl = store.downloads_of(name)
        body = admin_tabs("users") + flash_box()
        if not is_admin(name):
            body += ('<div class="panel"><h2>🛠 مدیریت کاربر</h2>'
                     f'<form method="post" action="/admin/user/{quote(name)}/password">'
                     '<label for="np">رمز جدید</label>'
                     '<input id="np" name="password" type="password" dir="ltr" required minlength="6" maxlength="128" autocomplete="new-password">'
                     '<button type="submit">🔑 تغییر رمز</button></form>'
                     f'<form method="post" action="/admin/user/{quote(name)}/delete" '
                     'onsubmit="return confirm(\'کاربر و همه فایل‌ها و تاریخچه‌اش پاک شود؟\')">'
                     '<button class="ghost" type="submit">🗑 حذف کاربر</button></form></div>')
        body += '<div class="panel"><h2>📥 دانلودها</h2>'
        body += "".join(
            f'<div class="box small">{e(d["created"])}  |  {e(d["quality"] or "")}\n{e(d["filename"] or "")}\n{e(d["url"] or "")}</div>'
            for d in dl) or '<div class="empty">هنوز چیزی نگرفته</div>'
        body += f'</div><div class="panel"><h2>📁 فایل‌ها (data/{e(name)})</h2>'
        body += "".join(
            f'<div class="frow"><span class="fi">🎞</span><a class="file" href="/admin/get/{quote(name)}/{quote(i["name"])}">{e(i["name"])}</a></div>'
            for i in store.list_files_info(name)) or '<div class="empty">پوشه خالی است</div>'
        return render("کاربر: " + name, body + "</div>")

    @app.route("/admin/get/<name>/<path:fn>")
    def admin_get(name, fn):
        need_admin()
        name = store.canonical(name) or abort(404)
        p = store.safe_file(name, fn) or abort(404)
        return send_file(p, as_attachment=True)

    @app.route("/api/plugins")
    def plugins():
        need_admin()
        return jsonify(PLUGINS)

    @app.route("/api/job/<jid>")
    def job(jid):
        j = ctx.jobs.get(jid)
        if not j or (j.get("_user") != g.user and not is_admin(g.user)):
            return jsonify({"status": "error", "error": "کار نامعتبر"})
        return jsonify(ctx.jobs.public(jid))

    @app.route("/api/health")
    def health():
        return jsonify(ok=True)

    load_plugins(ctx)

    if store.retention_days:
        def expiry_loop():
            while True:
                try:
                    store.cleanup_expired()
                except Exception:
                    app.logger.exception("expiry cleanup failed")
                time.sleep(3600)
        threading.Thread(target=expiry_loop, daemon=True, name="expiry").start()
    return app


def main():
    cfg = load_config()
    if "--reset-admin" in sys.argv:
        import getpass
        _d = Path(cfg["data_dir"])
        i = sys.argv.index("--reset-admin")
        given = sys.argv[i + 1] if len(sys.argv) > i + 1 else None
        if given is None:
            try:
                given = getpass.getpass(f"New password for {ADMIN_NAME} (just press Enter = default password): ")
            except (EOFError, KeyboardInterrupt):
                given = ""
        if given and len(given) < 6:
            print("Password must be at least 6 characters.")
            sys.exit(EXIT_FATAL)
        st = Store(_d if _d.is_absolute() else BASE / _d, BASE / "private")
        st.reset_admin(given or None, use_default=not given)
        print(f"\nPassword for {ADMIN_NAME} was set" + ("" if given else " (default password)") + ".\n")
        sys.exit(0)

    port = int(cfg["port"])
    probe = socket.socket()
    try:
        probe.bind((cfg["host"], port))
    except OSError:
        print(f"Port {port} is already in use. Change 'port' in config.json.")
        sys.exit(EXIT_FATAL)
    finally:
        probe.close()

    app = create_app(cfg)
    if app.store.ensure_admin():
        print("=" * 52)
        print("  ADMIN account created")
        print(f"  username: {ADMIN_NAME}")
        print("  password: admin")
        print("  Change it:  start.bat reset  (python app.py --reset-admin)")
        print("=" * 52)
    elif app.store.admin_has_default_pw():
        print("  [!] The admin still has the default password (admin). Change it: start.bat reset")
    if IN_DOCKER:
        print(f"Server is running (port {port}).")
    else:
        print(f"\nLocal:  http://localhost:{port}")
        if cfg["host"] not in ("127.0.0.1", "localhost"):
            for ip in lan_ips():
                print(f"LAN:    http://{ip}:{port}")
    bad = [p["name"] for p in PLUGINS if not p["ok"]]
    if bad:
        print("Plugins failed:", ", ".join(bad), "(see private/server.log)")
    print()
    if cfg.get("open_browser"):
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    try:
        from waitress import serve
        serve(app, host=cfg["host"], port=port, threads=int(cfg.get("threads", 16)), ident="server",
              connection_limit=200, channel_timeout=120, max_request_body_size=1024 * 1024,
              expose_tracebacks=False, clear_untrusted_proxy_headers=True)
    except ImportError:
        app.run(host=cfg["host"], port=port, threaded=True)


if __name__ == "__main__":
    main()
