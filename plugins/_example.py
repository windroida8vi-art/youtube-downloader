# Template for a new feature. Copy to plugins/mything.py (no leading underscore), restart start.bat.
# It appears on the home page automatically at /mything/
META = {"title": "نمونه", "icon": "🧩", "desc": "افزونه‌ی نمونه"}

def register(ctx):
    bp = ctx.blueprint()          # mounted at /<file name>/

    @bp.route("/")
    def page():
        return ctx.render(META["title"], "<p>سلام</p>")

    # Long tasks: jid = ctx.jobs.start(fn, args...) ; fn(job, args) sets job["percent"], job["message"].
    # In the page JS, call pollJob(jid, cb) to follow progress.
    # Config values: ctx.config["download_dir"] etc. (config.json)
