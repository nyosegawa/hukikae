"""Minimal REST client for the Gemini Interactions and Files APIs.

The key comes from GEMINI_API_KEY or ~/.config/gemini/api_key. Every call appends its token usage to
GEMINI_USAGE_LOG (JSON lines) when that variable is set.
"""
from __future__ import annotations

import base64
import http.client
import json
import mimetypes
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://generativelanguage.googleapis.com"
NEON = "gemini-4-neon"
TTS = "gemini-3.8-flash-tts"
RETRY_STATUS = ("429", "500", "502", "503", "504")

_key: str | None = None
_usage_lock = threading.Lock()


class GeminiError(RuntimeError):
    pass


def _api_key() -> str:
    global _key
    if _key is None:
        _key = os.environ.get("GEMINI_API_KEY") or Path("~/.config/gemini/api_key").expanduser().read_text().strip()
    return _key


def _request(method, url, body=None, headers=None, timeout=600):
    h = {"x-goog-api-key": _api_key(), **(headers or {})}
    data = None
    if body is not None:
        data = bytes(body) if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode()
        if not isinstance(body, (bytes, bytearray)):
            h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise GeminiError(f"{e.code} {e.read().decode(errors='replace')[:2000]}") from None


# a connection dropped, stalled or cut off while the answer was being read
DROPPED = (TimeoutError, ConnectionError, urllib.error.URLError, ssl.SSLError, http.client.HTTPException,
           json.JSONDecodeError)


def _with_retries(what: str, fn, attempts: int = 5):
    """Retry fn on rate limits, server errors and dropped or stalled connections. fn reads the answer too, since
    a connection can drop while it is being read."""
    for i in range(attempts):
        try:
            return fn()
        except GeminiError as e:
            if not str(e).startswith(RETRY_STATUS) or i == attempts - 1:
                raise
            err = e
        except DROPPED as e:
            if i == attempts - 1:
                raise GeminiError(f"{what}: {e!r}") from None
            err = e
        wait = min(60, 5 * 2 ** i)
        print(f"[gemini] {what}: {str(err)[:200]}; retry in {wait}s", file=sys.stderr, flush=True)
        time.sleep(wait)


def _log_usage(model: str, resp: dict) -> None:
    path = os.environ.get("GEMINI_USAGE_LOG")
    if not path:
        return
    rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "caller": Path(sys.argv[0]).stem,
           "usage": resp.get("usage")}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with _usage_lock, open(path, "a") as f:
        f.write(json.dumps(rec) + "\n")


def upload(path: Path, mime_type: str | None = None, deadline: float = 900) -> dict:
    """Upload a file with the resumable protocol and wait until it is ACTIVE."""
    path = Path(path)
    mime_type = mime_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    size = path.stat().st_size

    def send():
        start = _request("POST", f"{BASE}/upload/v1beta/files", body={"file": {"display_name": path.name}},
                         headers={"X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                                  "X-Goog-Upload-Header-Content-Length": str(size),
                                  "X-Goog-Upload-Header-Content-Type": mime_type})
        url = start.headers["x-goog-upload-url"]
        start.read()
        req = urllib.request.Request(url, data=path.read_bytes(), method="POST", headers={
            "Content-Length": str(size), "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=900).read())["file"]
        except urllib.error.HTTPError as e:
            raise GeminiError(f"{e.code} upload: {e.read().decode(errors='replace')[:1000]}") from None

    f = _with_retries(f"upload {path.name}", send)
    t_end = time.time() + deadline
    while f.get("state") == "PROCESSING":
        if time.time() > t_end:
            raise GeminiError(f"{f['name']} still PROCESSING after {deadline}s")
        time.sleep(3)
        name = f["name"]
        f = _with_retries("file status", lambda n=name: json.loads(_request("GET", f"{BASE}/v1beta/{n}").read()))
    if f.get("state") not in (None, "ACTIVE"):
        raise GeminiError(f"{f['name']} state {f.get('state')}")
    return f


def media_part(file: dict) -> dict:
    mime = file.get("mimeType") or file.get("mime_type")
    kind = next((k for k in ("video", "audio", "image") if mime.startswith(k + "/")), "document")
    return {"type": kind, "uri": file["uri"], "mime_type": mime}


def interaction(model: str, content, response_format=None, generation_config=None, timeout: float = 600) -> dict:
    body = {"model": model, "input": content}
    if response_format is not None:
        body["response_format"] = response_format
    if generation_config is not None:
        body["generation_config"] = generation_config
    resp = _with_retries(model, lambda: json.loads(
        _request("POST", f"{BASE}/v1beta/interactions", body=body, timeout=timeout).read() or b"{}"))
    _log_usage(model, resp)
    return resp


def _output_parts(resp: dict) -> list:
    parts = [p for s in resp.get("steps", []) if s.get("type") == "model_output" for p in s.get("content", [])]
    return parts or resp.get("outputs", [])


def ask_json(parts: list, schema: dict, thinking: str = "medium", model: str = NEON, attempts: int = 3) -> dict:
    """Ask for a JSON answer that follows schema; malformed answers are asked again."""
    content = [{"type": "user_input", "content": parts}] if isinstance(parts, list) else parts
    fmt = {"type": "text", "mime_type": "application/json", "schema": schema}
    # the script of a 5-minute chapter with 180 lines, thought through at "high", once took 583 s to answer
    timeout = 1500 if thinking == "high" else 600
    for i in range(attempts):
        resp = interaction(model, content, response_format=fmt, generation_config={"thinking_level": thinking},
                           timeout=timeout)
        text = "".join(p.get("text", "") for p in _output_parts(resp) if p.get("type") in (None, "text"))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if i == attempts - 1:
                raise GeminiError(f"{model} returned invalid JSON: {text[:300]!r}") from None


def tts(text: str, voice: str, style: str | None = None, sample_rate: int = 24000) -> bytes:
    """Synthesize one speaker and return WAV bytes."""
    item = {"type": "text", "text": text}
    if style:
        item["annotations"] = [{"type": "speech_metadata", "style": style}]
    resp = interaction(TTS, [{"type": "user_input", "content": [item]}], timeout=180,
                       response_format={"type": "audio", "mime_type": "audio/wav", "sample_rate": sample_rate},
                       generation_config={"speech_config": [{"voice": voice}]})
    for p in _output_parts(resp):
        if p.get("type") == "audio" or "data" in p:
            return base64.b64decode(p["data"])
    raise GeminiError(f"no audio in response: {json.dumps(resp)[:500]}")


PRICES = {  # USD per 1M tokens (input, output), list prices in December 2026
    NEON: (3.0, 15.0),
    TTS: (0.5, 9.0),
}
NEW_PRICES = ("2027-01-01", {TTS: (1.0, 18.0)})  # from this day (the usage log's local time)


def usage_cost(log_path: Path) -> dict[str, dict]:
    """Calls, tokens and cost per model from a usage log; thinking tokens are billed as output."""
    out: dict[str, dict] = {}
    for line in Path(log_path).read_text().splitlines():
        rec = json.loads(line)
        u = rec.get("usage") or {}
        m = out.setdefault(rec["model"], {"calls": 0, "input": 0, "output": 0, "usd": 0.0})
        tin, tout = u.get("total_input_tokens", 0), u.get("total_output_tokens", 0) + u.get("total_thought_tokens", 0)
        prices = NEW_PRICES[1] if rec.get("time", "") >= NEW_PRICES[0] else {}
        price_in, price_out = prices.get(rec["model"]) or PRICES.get(rec["model"], (0.0, 0.0))
        m["calls"] += 1
        m["input"] += tin
        m["output"] += tout
        m["usd"] += (tin * price_in + tout * price_out) / 1e6
    return out


def voices(language_code: str, cache: Path | None = None) -> list[dict]:
    """Prebuilt TTS voices for a language, cached as JSON when cache is given."""
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text())
    out, token = [], None
    while True:
        q = {"pageSize": "200", "language_code": language_code, **({"pageToken": token} if token else {})}
        url = f"{BASE}/v1beta/voices?{urllib.parse.urlencode(q)}"
        d = _with_retries("voices", lambda u=url: json.loads(_request("GET", u, timeout=60).read()))
        out += [{k: v for k, v in voice.items() if k != "sample_audio"} for voice in d.get("voices", [])]
        token = d.get("nextPageToken")
        if not token:
            break
    if cache and out:  # an empty answer is not kept, so the next call asks again
        cache = Path(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f".{cache.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1))
        os.replace(tmp, cache)  # a reader at the same time sees the old file or the whole new one
    return out
