"""User database (SQLite) + per-user folders.
Layout next to app.py:
  data/<username>/...   -> files each user downloaded (one folder per user)
  private/app.db        -> users + download history (never served to anyone)
  private/cookies.txt   -> optional YouTube cookies (never served to anyone)
  private/secret_key    -> session signing key
"""
import os, re, sqlite3, secrets, time, hashlib, shutil
from datetime import datetime
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash

# Default admin account: username "admin", password "admin" (only the hash is in the code).
# Change it right after the first login: run  start.bat reset  (or  python app.py --reset-admin).
DEFAULT_ADMIN_PW_HASH = "scrypt:32768:8:1$kmpDVTKVxm96A74f$4ee904dbef46a1bbb2331dc02f219ce6669836c9caf5afc61a00876ea1b59375c976cc31cd174af80262b93d50a31b5d0520794d93a9905fcc4635a03287e318"
ADMIN_NAME = "admin"              # the ONLY account with system access
NAME_RE = re.compile(r"[A-Za-z0-9_]{3,24}")
_RESERVED = ({"con", "prn", "aux", "nul"}
             | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)})


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def is_admin(name):
    return bool(name) and name.lower() == ADMIN_NAME.lower()


class Store:
    def __init__(self, data_dir, private_dir):
        self.dir = Path(data_dir)
        self.private = Path(private_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.private.mkdir(parents=True, exist_ok=True)
        self.db = self.private / "app.db"
        self._run("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, "
                  "username TEXT UNIQUE COLLATE NOCASE NOT NULL, pw TEXT NOT NULL, created TEXT NOT NULL)")
        self._run("CREATE TABLE IF NOT EXISTS downloads(id INTEGER PRIMARY KEY, "
                  "username TEXT NOT NULL COLLATE NOCASE, url TEXT, quality TEXT, filename TEXT, created TEXT NOT NULL)")
        self._run("CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY, "
                  "username TEXT NOT NULL COLLATE NOCASE, name TEXT NOT NULL, created TEXT NOT NULL)")
        self._run("CREATE TABLE IF NOT EXISTS playlist_items(id INTEGER PRIMARY KEY, "
                  "playlist_id INTEGER NOT NULL, filename TEXT NOT NULL, UNIQUE(playlist_id, filename))")
        self._run("CREATE TABLE IF NOT EXISTS media_meta(username TEXT NOT NULL COLLATE NOCASE, filename TEXT NOT NULL, "
                  "size INTEGER, mtime INTEGER, duration INTEGER, PRIMARY KEY(username, filename))")
        self.retention_days = 0          # 0 = never delete (set by configure())
        self.unlimited = {ADMIN_NAME.lower()}
        self._since = 0.0

    def _run(self, sql, args=()):
        c = sqlite3.connect(self.db, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            rows = c.execute(sql, args).fetchall()
            c.commit()
            return rows
        finally:
            c.close()

    # ---- limits: unlimited accounts + automatic expiry of old files ----
    def configure(self, retention_days=0, unlimited_users=()):
        """retention_days: files of normal users are deleted this many days after download (0 = never).
        unlimited_users (and the admin): no size limit, no quota, files never expire."""
        self.retention_days = max(0, int(retention_days or 0))
        self.unlimited = {str(u).strip().lower() for u in unlimited_users if str(u).strip()} | {ADMIN_NAME.lower()}
        self._since = 0.0
        if self.retention_days:
            # Nothing is ever deleted earlier than `retention_days` after this feature was first switched on,
            # so old files of existing users are not wiped by surprise on the first start.
            f = self.private / "retention_since"
            try:
                self._since = float(f.read_text("utf-8").strip())
            except (OSError, ValueError):
                self._since = time.time()
                try:
                    f.write_text(str(self._since), "utf-8")
                except OSError:
                    pass

    def is_unlimited(self, name):
        return bool(name) and name.lower() in self.unlimited

    def _db_times(self, name):
        out = {}
        for r in self._run("SELECT filename, MAX(created) AS c FROM downloads WHERE username=? GROUP BY filename", (name,)):
            try:
                out[r["filename"]] = datetime.strptime(r["c"], "%Y-%m-%d %H:%M").timestamp()
            except (ValueError, TypeError):
                pass
        return out

    def expires_at(self, name, fn, mtime, db_times):
        """Unix time when this file will be auto-deleted, or None if it never expires."""
        if not self.retention_days or self.is_unlimited(name):
            return None
        return max(mtime, db_times.get(fn, 0), self._since) + self.retention_days * 86400

    def cleanup_expired(self):
        """Delete files of normal users older than retention_days. Returns how many were removed."""
        if not self.retention_days:
            return 0
        now, n = time.time(), 0
        for u in self.dir.iterdir():
            if not u.is_dir() or not NAME_RE.fullmatch(u.name) or self.is_unlimited(u.name):
                continue
            times = self._db_times(u.name)
            for p in u.iterdir():
                if not p.is_file() or p.name.startswith("."):
                    continue
                try:
                    exp = self.expires_at(u.name, p.name, p.stat().st_mtime, times)
                    if exp and exp < now:
                        p.unlink()
                        self.delete_downloads_for_file(u.name, p.name)
                        n += 1
                except OSError:
                    pass            # in use right now (Windows): next round
            if n:
                try:
                    self.prune_meta(u.name)
                except (OSError, sqlite3.Error):
                    pass
        return n

    # ---- cover pictures (data/<user>/.meta/<file>.jpg) and durations ----
    def meta_dir(self, name):
        d = self.user_dir(name) / ".meta"
        d.mkdir(exist_ok=True)
        return d

    def cover_path(self, name, fn):
        return self.meta_dir(name) / (os.path.basename(fn) + ".jpg")

    def meta_of(self, name):
        return {r["filename"]: (r["size"], r["mtime"], r["duration"])
                for r in self._run("SELECT filename,size,mtime,duration FROM media_meta WHERE username=?", (name,))}

    def set_duration(self, name, fn, size, mtime, dur):
        self._run("INSERT OR REPLACE INTO media_meta(username,filename,size,mtime,duration) VALUES(?,?,?,?,?)",
                  (name, fn, int(size), int(mtime), -1 if dur is None else int(dur)))

    def prune_meta(self, name):
        """Forget covers and durations of files that no longer exist."""
        d = self.user_dir(name)
        have = {p.name for p in d.iterdir() if p.is_file() and not p.name.startswith(".")}
        md = d / ".meta"
        if md.is_dir():
            for c in md.iterdir():
                base = c.name[:-5] if c.name.endswith(".none") else c.name
                if base.endswith(".jpg") and base[:-4] not in have:
                    c.unlink(missing_ok=True)
        for fn in list(self.meta_of(name)):
            if fn not in have:
                self._run("DELETE FROM media_meta WHERE username=? AND filename=?", (name, fn))

    def secret_key(self):
        f = self.private / "secret_key"
        if not f.exists():
            f.write_text(secrets.token_hex(32), "utf-8")
        return f.read_text("utf-8").strip()

    # ---- users ----
    def canonical(self, name):
        """Stored spelling of a username, or None if it does not exist."""
        if not name or not NAME_RE.fullmatch(name):
            return None
        r = self._run("SELECT username FROM users WHERE username=?", (name,))
        return r[0]["username"] if r else None

    def create_user(self, name, pw):
        if not NAME_RE.fullmatch(name or ""):
            return False, "نام کاربری باید ۳ تا ۲۴ حرف انگلیسی، عدد یا _ باشد"
        if name.lower() in _RESERVED or is_admin(name):
            return False, "این نام رزرو شده، یکی دیگر انتخاب کن"
        if len(pw) < 6 or len(pw) > 128:
            return False, "رمز باید حداقل ۶ حرف باشد"
        try:
            self._run("INSERT INTO users(username,pw,created) VALUES(?,?,?)",
                      (name, generate_password_hash(pw), now()))
        except sqlite3.IntegrityError:
            return False, "این نام کاربری قبلاً گرفته شده"
        self.user_dir(name)
        return True, name

    def verify(self, name, pw):
        r = self._run("SELECT username,pw FROM users WHERE username=?", (name,)) if NAME_RE.fullmatch(name or "") else []
        if not r:
            check_password_hash(generate_password_hash("x"), pw or "")   # equalize timing
            return None
        return r[0]["username"] if check_password_hash(r[0]["pw"], pw or "") else None

    def ensure_admin(self):
        """Creates the admin on first run with the default password (hash only); True if created."""
        if self.canonical(ADMIN_NAME):
            return False
        self.reset_admin(use_default=True)
        return True

    def admin_has_default_pw(self):
        r = self._run("SELECT pw FROM users WHERE username=?", (ADMIN_NAME,))
        return bool(r) and r[0]["pw"] == DEFAULT_ADMIN_PW_HASH

    def reset_admin(self, pw=None, use_default=False):
        """use_default -> default password hash; pw given -> that password (hashed); else random (returned once)."""
        shown = None
        if use_default:
            h = DEFAULT_ADMIN_PW_HASH
        else:
            shown = pw or secrets.token_urlsafe(9)
            h = generate_password_hash(shown)
        if self.canonical(ADMIN_NAME):
            self._run("UPDATE users SET pw=? WHERE username=?", (h, ADMIN_NAME))
        else:
            self._run("INSERT INTO users(username,pw,created) VALUES(?,?,?)", (ADMIN_NAME, h, now()))
        self.user_dir(ADMIN_NAME)
        return shown

    def pw_stamp(self, name):
        """Short fingerprint of the stored password hash: a password change/reset or a deleted+recreated
        account invalidates old login sessions."""
        r = self._run("SELECT pw FROM users WHERE username=?", (name,)) if NAME_RE.fullmatch(name or "") else []
        return hashlib.sha256(r[0]["pw"].encode()).hexdigest()[:16] if r else None

    def set_password(self, name, pw):
        name = self.canonical(name)
        if not name:
            return False, "کاربر پیدا نشد"
        if len(pw or "") < 6 or len(pw) > 128:
            return False, "رمز باید حداقل ۶ حرف باشد"
        self._run("UPDATE users SET pw=? WHERE username=?", (generate_password_hash(pw), name))
        return True, name

    def delete_user(self, name, remove_files=True):
        """Deletes the account + its history (+ its folder). The admin can never be deleted."""
        name = self.canonical(name)
        if not name:
            return False, "کاربر پیدا نشد"
        if is_admin(name):
            return False, "حساب مدیر پاک نمی‌شود"
        self._run("DELETE FROM downloads WHERE username=?", (name,))
        self._run("DELETE FROM playlist_items WHERE playlist_id IN (SELECT id FROM playlists WHERE username=?)", (name,))
        self._run("DELETE FROM playlists WHERE username=?", (name,))
        self._run("DELETE FROM users WHERE username=?", (name,))
        if remove_files:
            d = (self.dir / name).resolve()
            if d.parent == self.dir.resolve() and d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        return True, name

    def all_downloads(self):
        return self._run("SELECT id,username,created,quality,filename,url FROM downloads ORDER BY id DESC")

    def delete_download_admin(self, did, remove_file=True):
        r = self._run("SELECT username,filename FROM downloads WHERE id=?", (did,))
        if not r:
            return False
        self._run("DELETE FROM downloads WHERE id=?", (did,))
        if r[0]["filename"]:
            self._run("DELETE FROM playlist_items WHERE filename=? AND playlist_id IN "
                      "(SELECT id FROM playlists WHERE username=?)", (r[0]["filename"], r[0]["username"]))
        if remove_file and r[0]["filename"]:
            p = self.safe_file(r[0]["username"], r[0]["filename"])
            if p:
                try:
                    p.unlink()
                except OSError:
                    pass
        return True

    def list_users(self):
        return self._run("SELECT u.username, u.created, "
                         "(SELECT COUNT(*) FROM downloads d WHERE d.username=u.username) AS n "
                         "FROM users u ORDER BY u.id")

    # ---- per-user folders / history ----
    def user_dir(self, name):
        if not NAME_RE.fullmatch(name or ""):
            raise ValueError("bad username")
        d = self.dir / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def log_download(self, name, url, quality, filename):
        self._run("INSERT INTO downloads(username,url,quality,filename,created) VALUES(?,?,?,?,?)",
                  (name, url, quality, filename, now()))
        r = self._run("SELECT MAX(id) AS i FROM downloads WHERE username=?", (name,))
        return r[0]["i"] if r else None

    def delete_downloads_for_file(self, name, filename):
        self._run("DELETE FROM downloads WHERE username=? AND filename=?", (name, filename))
        self._run("DELETE FROM playlist_items WHERE filename=? AND playlist_id IN "
                  "(SELECT id FROM playlists WHERE username=?)", (filename, name))

    def clear_downloads(self, name):
        self._run("DELETE FROM downloads WHERE username=?", (name,))
        self._run("DELETE FROM playlist_items WHERE playlist_id IN (SELECT id FROM playlists WHERE username=?)", (name,))

    # ---- playlists (per user) ----
    def playlists_of(self, name):
        out = []
        for r in self._run("SELECT id,name FROM playlists WHERE username=? ORDER BY id", (name,)):
            items = [i["filename"] for i in self._run(
                "SELECT filename FROM playlist_items WHERE playlist_id=? ORDER BY id", (r["id"],))]
            out.append({"id": r["id"], "name": r["name"], "items": items})
        return out

    def _own_playlist(self, name, pid):
        try:
            r = self._run("SELECT id FROM playlists WHERE id=? AND username=?", (int(pid), name))
        except (TypeError, ValueError):
            return None
        return r[0]["id"] if r else None

    def playlist_create(self, name, title):
        title = " ".join(str(title or "").split())[:60]
        if not title:
            return None
        if len(self._run("SELECT id FROM playlists WHERE username=?", (name,))) >= 100:
            return None
        self._run("INSERT INTO playlists(username,name,created) VALUES(?,?,?)", (name, title, now()))
        return self._run("SELECT MAX(id) AS i FROM playlists WHERE username=?", (name,))[0]["i"]

    def playlist_rename(self, name, pid, title):
        title = " ".join(str(title or "").split())[:60]
        pid = self._own_playlist(name, pid)
        if not pid or not title:
            return False
        self._run("UPDATE playlists SET name=? WHERE id=?", (title, pid))
        return True

    def playlist_delete(self, name, pid):
        pid = self._own_playlist(name, pid)
        if not pid:
            return False
        self._run("DELETE FROM playlist_items WHERE playlist_id=?", (pid,))
        self._run("DELETE FROM playlists WHERE id=?", (pid,))
        return True

    def playlist_add(self, name, pid, filename):
        pid = self._own_playlist(name, pid)
        if not pid or not self.safe_file(name, filename):
            return False
        self._run("INSERT OR IGNORE INTO playlist_items(playlist_id,filename) VALUES(?,?)", (pid, filename))
        return True

    def playlist_remove(self, name, pid, filename):
        pid = self._own_playlist(name, pid)
        if not pid:
            return False
        self._run("DELETE FROM playlist_items WHERE playlist_id=? AND filename=?", (pid, filename))
        return True

    def delete_download(self, name, did):
        if did:
            self._run("DELETE FROM downloads WHERE id=? AND username=?", (did, name))

    # ---- signup switch (admin toggles it) ----
    def signup_open(self):
        return not (self.private / "signup_closed").exists()

    def set_signup_open(self, open_):
        f = self.private / "signup_closed"
        if open_:
            f.unlink(missing_ok=True)
        else:
            f.write_text("1", "utf-8")

    def downloads_of(self, name, limit=200):
        return self._run("SELECT url,quality,filename,created FROM downloads "
                         "WHERE username=? ORDER BY id DESC LIMIT ?", (name, limit))

    def list_files(self, name, limit=100):
        d = self.user_dir(name)
        fs = sorted((p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")),
                    key=lambda p: p.stat().st_mtime, reverse=True)
        return [p.name for p in fs[:limit]]

    def list_files_info(self, name, limit=100):
        d = self.user_dir(name)
        times = self._db_times(name) if self.retention_days and not self.is_unlimited(name) else {}
        out = []
        for n in self.list_files(name, limit):
            try:
                st = (d / n).stat()
                exp = self.expires_at(name, n, st.st_mtime, times)
                out.append({"name": n, "size": st.st_size, "time": int(st.st_mtime),
                            "expires": int(exp) if exp else None})
            except OSError:
                pass
        return out

    def usage_bytes(self, name):
        """Total size of everything in a user's folder (temp downloads included)."""
        tot = 0
        for p in self.user_dir(name).rglob("*"):
            try:
                if p.is_file():
                    tot += p.stat().st_size
            except OSError:
                pass
        return tot

    def cleanup_temp(self):
        """Remove half-finished temp folders left by a crash or power loss."""
        import shutil
        for u in self.dir.iterdir():
            if u.is_dir():
                for t in u.glob(".dl_*"):
                    shutil.rmtree(t, ignore_errors=True)

    def totals(self):
        r = self._run("SELECT (SELECT COUNT(*) FROM users) AS u, (SELECT COUNT(*) FROM downloads) AS d")
        return r[0]["u"], r[0]["d"]

    def safe_file(self, name, fn):
        d = self.user_dir(name).resolve()
        p = (d / fn).resolve()
        return p if d in p.parents and p.is_file() else None
