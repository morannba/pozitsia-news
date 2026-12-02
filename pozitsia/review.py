"""Local approval screen: http://localhost:8765

Shows the morning drafts, lets you fix any text, then one click publishes the
checked ones (moves them to data/, rebuilds the site, git commit + push).

    python3 -m pozitsia.review
"""
import datetime as dt
import json
import os
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import build
from .common import ANALYSES, DRAFTS, REJECTED, ROOT, STORIES, esc, load_json, log, save_json, settings, sources_by_id

LOCK = threading.Lock()

EDITABLE = {
    "story": ["title", "tag", "summary_center", "summary_left", "summary_right", "common", "dispute"],
    "analysis": ["title", "intro", "bottom_line"],
}
LABELS = {"title": "כותרת", "tag": "תגית", "summary_center": "סיכום (מרכז)", "summary_left": "איך השמאל מציג",
          "summary_right": "איך הימין מציג", "common": "משותף לכל המקורות", "dispute": "נקודת המחלוקת",
          "intro": "פתיח", "bottom_line": "שורה תחתונה"}

CSS = """body{font-family:-apple-system,'Heebo',sans-serif;direction:rtl;background:#f4f4f2;margin:0;color:#1a1a1a}
header{background:#0D3F7A;color:#fff;padding:14px 24px;display:flex;justify-content:space-between;align-items:center;position:sticky;top:0;z-index:5}
header b{font-size:20px} main{max-width:900px;margin:0 auto;padding:20px}
.d{background:#fff;border:1px solid #ddd;border-radius:12px;padding:16px 18px;margin-bottom:16px}
.d.off{opacity:.45} .top{display:flex;gap:12px;align-items:center;margin-bottom:10px}
.top label{font-weight:700;font-size:15px;display:flex;gap:8px;align-items:center}
.kind{font-size:11px;background:#EEF4FC;color:#185FA5;padding:2px 8px;border-radius:20px;font-weight:700}
.f{margin-bottom:10px} .f span{display:block;font-size:11px;font-weight:700;color:#888;margin-bottom:3px}
textarea,input[type=text]{width:100%;box-sizing:border-box;font:inherit;font-size:14px;padding:8px 10px;border:1px solid #ddd;border-radius:6px;direction:rtl}
textarea{min-height:58px;resize:vertical} .src{font-size:12.5px;color:#555;margin:2px 0}
.src a{color:#185FA5} .bar{display:flex;height:6px;border-radius:3px;overflow:hidden;margin:6px 0 10px}
button.go{background:#2A7A2A;color:#fff;border:0;font:inherit;font-weight:700;font-size:15px;padding:10px 22px;border-radius:8px;cursor:pointer}
button.sec{background:#fff;color:#0D3F7A;border:1px solid #fff;font:inherit;font-weight:600;padding:8px 14px;border-radius:8px;cursor:pointer;margin-left:8px}
.msg{background:#E8F5E9;border:1px solid #A5D6A7;padding:12px 16px;border-radius:8px;margin-bottom:16px;white-space:pre-wrap}
.err{background:#FDECEA;border-color:#F5B7B1} a.site{color:#fff}"""


def drafts():
    out = []
    for p in sorted(DRAFTS.glob("*.json")):
        d = load_json(p)
        if d:
            out.append(d)
    return out


def card(d, srcs):
    kind = d.get("type", "story")
    fields = "".join(
        f'<div class="f"><span>{LABELS[k]}</span>'
        + (f'<input type="text" name="{d["id"]}::{k}" value="{esc(d.get(k, ""))}">' if k in ("title", "tag")
           else f'<textarea name="{d["id"]}::{k}">{esc(d.get(k, ""))}</textarea>')
        + "</div>"
        for k in EDITABLE[kind] if k in d)
    if kind == "story":
        b = d["bias"]
        extra = (f'<div class="bar"><div style="width:{b["l"]}%;background:#C94B7B"></div><div style="width:{b["c"]}%;background:#ccc"></div>'
                 f'<div style="width:{b["r"]}%;background:#185FA5"></div></div>')
        extra += "".join(f'<div class="src">• <b>{esc(srcs.get(x["source"], {}).get("name", x["source"]))}</b>: '
                         f'<a href="{esc(x["link"])}" target="_blank">{esc(x["title"])}</a></div>' for x in d["sources"])
        if d.get("image"):
            extra += f'<div class="src">תמונה מ{esc(d["image"]["credit"])}: <a href="{esc(d["image"]["url"])}" target="_blank">צפייה</a> <label><input type="checkbox" name="{d["id"]}::noimg"> בלי תמונה</label></div>'
    else:
        kp = "\n".join(d.get("key_points", []))
        fields += f'<div class="f"><span>5 נקודות (שורה לכל נקודה)</span><textarea name="{d["id"]}::key_points" style="min-height:120px">{esc(kp)}</textarea></div>'
        extra = "".join(f'<div class="src">• <b>{esc(x["name"])}</b>: <a href="{esc(x["link"])}" target="_blank">{esc(x["title"])}</a></div>' for x in d["sources"])
    label = "סיפור" if kind == "story" else "תמונת מצב"
    return f"""<div class="d"><div class="top"><label><input type="checkbox" name="pub" value="{d['id']}" checked onchange="this.closest('.d').classList.toggle('off',!this.checked)"> לפרסם</label>
<span class="kind">{label}</span><span style="font-size:12px;color:#999">{esc(d.get('date', ''))}</span></div>{fields}{extra}</div>"""


def page(msg="", err=False):
    srcs = sources_by_id()
    ds = drafts()
    body = "".join(card(d, srcs) for d in ds) or "<p>אין טיוטות שמחכות לאישור. הן נוצרות כל בוקר אוטומטית.</p>"
    note = f'<div class="msg{" err" if err else ""}">{esc(msg)}</div>' if msg else ""
    btn = '<button class="go" type="submit">פרסום המסומנים ✓</button>' if ds else ""
    return f"""<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>פוזיציה · אישור</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body>
<header><b>פוזיציה · אישור טיוטות ({len(ds)})</b><div>
<form method="post" action="/run" style="display:inline"><button class="sec" title="מריץ את האיסוף עכשיו, לוקח כמה דקות">הרצה עכשיו</button></form>
<a class="site" href="{settings()['site_url']}" target="_blank">לאתר ←</a></div></header>
<main>{note}<form method="post" action="/publish">{body}<p style="font-size:13px;color:#777">טיוטות שלא מסומנות יועברו לארכיון הנדחים.</p>{btn}</form></main></body></html>"""


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=120,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def _unstick():
    """A run that died mid-rebase leaves the repo stuck and every later pull fails. Clear it."""
    if (ROOT / ".git" / "rebase-merge").exists() or (ROOT / ".git" / "rebase-apply").exists():
        _git("rebase", "--abort")


def git_publish(n):
    if not settings().get("git_push", True):
        return "git_push כבוי בהגדרות, האתר נבנה רק מקומית."
    _unstick()
    cmds = [["git", "add", "-A", "data", "docs"],
            ["git", "commit", "-m", f"Publish {n} items ({dt.date.today()})"],
            ["git", "pull", "--rebase", "--autostash"],
            ["git", "push"]]
    out = []
    for c in cmds:
        for attempt in range(4):  # another git process (e.g. the morning run's pull) may hold the lock
            r = subprocess.run(c, cwd=ROOT, capture_output=True, text=True, timeout=120,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            if r.returncode == 0 or c[1] == "commit":
                break
            time.sleep(10)
        out.append(f"$ {' '.join(c)}\n{(r.stdout + r.stderr).strip()}")
        if r.returncode != 0 and c[1] == "pull":
            # usually a conflict in generated docs/: keep our data, then rebuild docs from the merged data
            _git("rebase", "--abort")
            r = _git("pull", "--rebase", "--autostash", "-X", "theirs")
            out.append(f"$ git pull -X theirs\n{(r.stdout + r.stderr).strip()}")
            if r.returncode == 0:
                from . import build
                build.main()
                _git("add", "-A", "data", "docs")
                _git("commit", "-m", "Rebuild after merge")
        if r.returncode != 0 and c[1] != "commit":
            _unstick()
            raise RuntimeError("\n".join(out))
    return "פורסם ונדחף ל-GitHub. האתר יתעדכן תוך דקה-שתיים."


def publish(form):
    chosen = set(form.get("pub", []))
    n = 0
    published = []
    for d in drafts():
        did = d["id"]
        src_path = DRAFTS / f"{did}.json"
        if did not in chosen:
            d["status"] = "rejected"
            save_json(REJECTED / f"{did}.json", d)
            src_path.unlink()
            continue
        for k in EDITABLE[d.get("type", "story")]:
            v = form.get(f"{did}::{k}")
            if v is not None:
                d[k] = v[0].strip()
        if d.get("type") == "analysis" and form.get(f"{did}::key_points"):
            d["key_points"] = [x.strip() for x in form[f"{did}::key_points"][0].splitlines() if x.strip()]
        if form.get(f"{did}::noimg"):
            d["image"] = None
        d["status"] = "published"
        d["published_at"] = dt.datetime.now().isoformat(timespec="minutes")
        save_json((ANALYSES if d.get("type") == "analysis" else STORIES) / f"{did}.json", d)
        src_path.unlink()
        n += 1
        if d.get("type") != "analysis":
            published.append(f"/story/{did}.html")
    build.main()
    if not n:
        return "לא סומן אף פריט, הכול הועבר לנדחים."
    msg = git_publish(n)
    from .indexnow import ping_later
    ping_later(published)
    return msg


class H(BaseHTTPRequestHandler):
    def _send(self, html, code=200):
        b = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send(page())

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8"), keep_blank_values=True)
        if not LOCK.acquire(blocking=False):
            return self._send(page("פעולה אחרת עדיין רצה, נסו שוב בעוד רגע.", True))
        try:
            if self.path == "/publish":
                msg = publish(form)
                self._send(page(msg))
            elif self.path == "/run":
                subprocess.Popen(["/bin/bash", str(ROOT / "scripts" / "run_daily.sh")], cwd=ROOT)
                self._send(page("האיסוף התחיל. רעננו את הדף בעוד 5-15 דקות."))
            else:
                self._send(page(), 404)
        except Exception as e:  # noqa: BLE001
            log("review: error", e)
            self._send(page(f"שגיאה: {e}", True))
        finally:
            LOCK.release()

    def log_message(self, *a):
        pass


def main():
    port = settings().get("review_port", 8765)
    log(f"review: http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    main()
