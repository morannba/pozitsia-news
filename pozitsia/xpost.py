"""Post the strongest new story to X (one per run, up to x_posts_per_day a day).

Keys live only on this Mac, outside the repo: ~/.pozitsia/x_keys.json
  {"api_key": "...", "api_secret": "...", "access_token": "...", "access_secret": "..."}
No keys file -> does nothing. Already-posted stories are remembered in logs/x_posted.json.

    python3 -m pozitsia.xpost            # normal run (called from run_daily.sh)
    python3 -m pozitsia.xpost --dry-run  # show what would be posted, post nothing
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .common import LOGS, STORIES, load_json, log, save_json, settings, sources_by_id

KEYS = Path.home() / ".pozitsia" / "x_keys.json"
STATE = LOGS / "x_posted.json"
ENDPOINT = "https://api.x.com/2/tweets"


def _pct(s):
    return urllib.parse.quote(str(s), safe="~-._")


def _auth_header(keys, method, url):
    """OAuth 1.0a user-context header. JSON bodies are not part of the signature."""
    oauth = {
        "oauth_consumer_key": keys["api_key"],
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": keys["access_token"],
        "oauth_version": "1.0",
    }
    params = "&".join(f"{_pct(k)}={_pct(v)}" for k, v in sorted(oauth.items()))
    base = "&".join([method.upper(), _pct(url), _pct(params)])
    key = f"{_pct(keys['api_secret'])}&{_pct(keys['access_secret'])}"
    oauth["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{_pct(k)}="{_pct(v)}"' for k, v in sorted(oauth.items()))


def post(keys, text):
    req = urllib.request.Request(ENDPOINT, data=json.dumps({"text": text}).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": _auth_header(keys, "POST", ENDPOINT)})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def pick(stories, posted, hours=12):
    """Newest-window story with the most outlets; one-sided stories (a blindspot) get a bonus."""
    cutoff = (dt.datetime.now() - dt.timedelta(hours=hours)).isoformat(timespec="minutes")
    best, score = None, -1
    for s in stories:
        if s["id"] in posted or s.get("status", "published") != "published":
            continue
        t = s.get("published_at") or s.get("created") or ""
        if t < cutoff:
            continue
        c = s.get("bias", {}).get("count", {})
        sc = len(s.get("sources", [])) + (2 if bool(c.get("left")) != bool(c.get("right")) else 0)
        if sc > score:
            best, score = s, sc
    return best


def main(dry=False):
    cfg = settings()
    keys = load_json(KEYS, None)
    if not keys and not dry:
        return log("xpost: no keys file, skipping")
    state = load_json(STATE, None) or {"posted": [], "days": {}}
    today = dt.date.today().isoformat()
    limit = cfg.get("x_posts_per_day", 3)
    if state["days"].get(today, 0) >= limit and not dry:
        return log(f"xpost: daily limit {limit} reached")
    stories = [load_json(p) for p in STORIES.glob("*.json")]
    s = pick([x for x in stories if x], set(state["posted"]))
    if not s:
        return log("xpost: no new story to post")
    from .build import x_post_text
    text = x_post_text(s, sources_by_id(), campaign="auto")
    if dry:
        print(text)
        return
    time.sleep(cfg.get("x_wait_seconds", 150))  # let GitHub Pages deploy the story so X can show its card
    try:
        res = post(keys, text)
    except urllib.error.HTTPError as e:
        return log(f"xpost: failed HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    except Exception as e:  # noqa: BLE001
        return log("xpost: failed:", e)
    state["posted"] = (state["posted"] + [s["id"]])[-500:]
    state["days"] = {today: state["days"].get(today, 0) + 1}
    save_json(STATE, state)
    log(f"xpost: posted {s['id']} -> {res.get('data', {}).get('id')}")


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
