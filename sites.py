"""Supported download sites (shared by the downloader, the player categories and the help page).
Add a site: one line here + its host in config.json "allowed_hosts" (or set allowed_hosts to [] = any public site)."""
from urllib.parse import urlparse

# key: (label, icon, hosts)
SITES = {
    "youtube":     ("یوتوب", "▶️", ["youtube.com", "youtu.be", "youtube-nocookie.com"]),
    "instagram":   ("اینستاگرام", "📸", ["instagram.com", "instagr.am"]),
    "tiktok":      ("تیک‌تاک", "🎶", ["tiktok.com"]),
    "twitter":     ("ایکس (توییتر)", "🐦", ["twitter.com", "x.com"]),
    "facebook":    ("فیسبوک", "📘", ["facebook.com", "fb.watch"]),
    "reddit":      ("ردیت", "👽", ["reddit.com", "redd.it"]),
    "soundcloud":  ("ساندکلاد", "🔊", ["soundcloud.com"]),
    "vimeo":       ("ویمیو", "🎬", ["vimeo.com"]),
    "dailymotion": ("دیلی‌موشن", "📺", ["dailymotion.com", "dai.ly"]),
    "twitch":      ("توییچ", "🎮", ["twitch.tv"]),
    "pinterest":   ("پینترست", "📌", ["pinterest.com", "pin.it"]),
    "aparat":      ("آپارات", "🎞", ["aparat.com"]),
}


def default_hosts():
    return [h for _, _, hosts in SITES.values() for h in hosts]


def host_of(url):
    try:
        return (urlparse(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def site_of(url):
    """'youtube' / 'instagram' / 'tiktok' / ... or 'other'."""
    h = host_of(url)
    for key, (_, _, hosts) in SITES.items():
        if any(h == d or h.endswith("." + d) for d in hosts):
            return key
    return "other"


def label(key):
    return SITES[key][0] if key in SITES else "سایر"


def icon(key):
    return SITES[key][1] if key in SITES else "🌐"
