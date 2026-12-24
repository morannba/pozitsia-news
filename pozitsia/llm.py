"""Tiny client for the local Ollama server (no Claude tokens used)."""
import json
import re
import time
import urllib.error
import urllib.request

from .common import log, settings


def generate_json(prompt, system="", temperature=0.3, retries=3):
    """Ask the local model for a JSON object. Returns a dict (or raises)."""
    cfg = settings()
    body = {
        "model": cfg.get("model", "gemma3:12b"),
        "prompt": prompt,
        "system": system,
        "format": "json",
        "stream": False,
        "options": {"temperature": temperature, "num_ctx": cfg.get("num_ctx", 8192),
                    "repeat_penalty": 1.15, "num_predict": 2048},
        "keep_alive": "30m",
    }
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            cfg.get("ollama_url", "http://localhost:11434") + "/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                text = json.loads(r.read().decode("utf-8")).get("response", "")
            return _loads(text)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            last = e
            log(f"llm: attempt {attempt + 1} failed: HTTP {e.code} {detail}")
            if "repeat limit" in detail:
                # gemma loops on Hebrew under JSON mode; retry free-form (we still parse the JSON out)
                body.pop("format", None)
                body["options"]["repeat_penalty"] = 1.3
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"llm: attempt {attempt + 1} failed: {type(e).__name__}: {e}")
        if attempt < retries:
            # give Ollama time to reload the model / free memory before retrying
            time.sleep(20 * (attempt + 1))
            body["options"]["temperature"] = min(0.9, body["options"]["temperature"] + 0.25)
    raise RuntimeError(f"local model failed: {last}")


def _loads(text):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def ping():
    cfg = settings()
    with urllib.request.urlopen(cfg.get("ollama_url", "http://localhost:11434") + "/api/tags", timeout=5) as r:
        names = [m["name"] for m in json.loads(r.read()).get("models", [])]
    return cfg.get("model") in names or any(n.startswith(cfg.get("model", "")) for n in names), names
