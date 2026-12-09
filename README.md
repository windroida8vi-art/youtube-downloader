# Home Server — media downloader & player

A small self-hosted web app for your home network: paste a link, get the video or MP3, play it in the browser.
Built with Flask + [yt-dlp](https://github.com/yt-dlp/yt-dlp). Persian (RTL) interface, mobile-first, installable as a PWA.

> 🇮🇷 راهنمای فارسی: [README.fa.md](README.fa.md)

| Home | Downloader | Player | Admin → System |
|---|---|---|---|
| ![home](docs/screenshots/home.jpg) | ![downloader](docs/screenshots/downloader.jpg) | ![player](docs/screenshots/player.jpg) | ![admin](docs/screenshots/admin-system.jpg) |

## Features

**Downloader**
- YouTube, Instagram (reels/posts/stories), TikTok, X/Twitter, Facebook, Reddit, SoundCloud, Vimeo, Dailymotion, Twitch, Pinterest, Aparat — add more in one line (`sites.py`).
- Quality: best, 4K/2160p, 1440p, 1080p, 720p, 480p, 360p, 240p, 144p, or audio-only MP3. The number is a ceiling; the real quality is reported.
- **Playlists**: tick "whole playlist" (auto-ticked for `/playlist?list=` links). Optional range such as `1-10` or `3,5,8-12`. Every video goes through the normal single-video path, private/deleted ones are skipped, failures are listed, and the result becomes an ordered playlist in the player + a one-click ZIP.
- **Queue**: paste several links (one per line); each user's links run in order, one card per download with progress, size, speed and ETA.
- **Cancel** any download (running or queued) or "cancel all"; partial files are removed.
- Paste/clear buttons, share target (PWA) so "Share → Home Server" from your phone fills the link.

**Player** (`/player/`)
- Plays audio and video downloaded on the server, with seek, speed, shuffle, repeat, fullscreen, keyboard shortcuts and lock-screen controls.
- Personal playlists, per-site categories, search, cover art, durations and "resume where you left off".

**Accounts & limits**
- Sign-up (can be closed), per-user folders, scrypt-hashed passwords, login rate limiting.
- Limits per normal user (file size, folder size, files auto-deleted after N days) — configurable; chosen accounts can be unlimited.

**Admin panel** (`/admin`)
- Users, datasheet of all downloads (+ CSV), delete user/download, reset a user's password, open/close sign-up.
- **System** tab: disk usage per user, running downloads (with cancel), live-editable settings, last 100 log lines.

**Extras**
- Plugin system: drop a file in `plugins/` (see `plugins/_example.py`).
- Optional Docker mode (read-only container, only `data/` and `private/` are visible).
- Windows one-click launcher `start.bat` (installs Python/packages, keeps yt-dlp fresh).

## Quick start

### Windows
Double-click **`start.bat`**. It installs what is missing (Python via winget, packages, ffmpeg), updates yt-dlp, and starts the server.
If Docker Desktop is running it starts the isolated container instead.

### Linux / macOS / manual
```bash
python -m venv .venv && . .venv/bin/activate      # optional
pip install -r requirements.txt
python app.py
```
Open <http://localhost:8083> (or `http://<your-pc-ip>:8083` from the phone on the same Wi-Fi).

### Docker
```bash
docker compose up -d --build
```

### First login
| | |
|---|---|
| username | `admin` |
| password | `admin` |

**Change it right away:** `start.bat reset` (or `python app.py --reset-admin`; Docker: `docker compose run --rm app python app.py --reset-admin`).
The console warns on every start while the default password is still in use.

## Configuration (`config.json`, created on first run)

Most values can also be edited live in **Admin → System** (saved to `config.json`).

| Key | Default | Meaning |
|---|---|---|
| `host`, `port` | `0.0.0.0`, `8083` | where the server listens |
| `allowed_hosts` | all supported sites | only links from these hosts are accepted; `[]` = any public site |
| `max_parallel_downloads` | `2` | simultaneous downloads on the whole server (restart to change) |
| `max_file_mb` / `max_user_gb` | `4096` / `10` | limits for normal users |
| `retention_days` | `10` | normal users' files are deleted after this many days (`0` = never) |
| `unlimited_users` | `[]` | usernames without limits/expiry (the admin always is) |
| `max_playlist_items` / `max_playlist_items_unlimited` | `50` / `300` | videos per playlist |
| `max_queue_per_user` | `20` | links waiting in one user's queue |
| `instagram_all_items` | `false` | download every video of a multi-item Instagram post |
| `cookies_from_browser` | `"firefox"` | read login cookies from this browser (`null` = off) |
| `links` | – | support/social buttons shown on the home page (edit or remove) |

### Cookies (YouTube "sign in to confirm you're not a bot", Instagram, private content)
Export `cookies.txt` (Netscape format) from a logged-in browser with an extension such as *Get cookies.txt LOCALLY* and put it in `private/`
(`cookies.txt`, or per site: `instagram_cookies.txt`, `tiktok_cookies.txt`, …). Use a secondary account.

### TikTok
Needs `curl_cffi` (already in `requirements.txt`). Manual: `pip install -U "yt-dlp[default,curl-cffi]"`.

## Project layout
```
app.py            core: config, login/sessions, admin, jobs, plugin loader, PWA manifest
users.py          SQLite store (users, history, playlists, cover/duration cache)
sites.py          supported sites
media.py          ffmpeg helpers (duration, cover pictures)
help_page.py      in-app help (Persian)
plugins/youtube.py   downloader (queue, cancel, playlists)
plugins/player.py    player + playlists + covers
static/           CSS, background, icons, PWA icons
start.bat, Dockerfile, docker-compose.yml
```
Runtime data (never commit): `data/` (downloads, one folder per user) and `private/` (database, secret key, cookies, `server.log`).

## Notes
- The **PWA install and share-target** features only work over **HTTPS** (or `localhost`); everything else works on plain HTTP.
- Running downloads are kept in memory: restarting the server cancels them.
- Meant for a trusted home network. If you expose it to the internet, put it behind HTTPS (reverse proxy), change the admin password, and think about `allowed_hosts`, limits and sign-up.
- **Use it only for content you have the right to download.** Respect the terms of service of the sites and copyright law in your country.

## License
[MIT](LICENSE)
