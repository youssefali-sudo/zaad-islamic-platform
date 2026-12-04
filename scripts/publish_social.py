#!/usr/bin/env python3
"""Publish only pre-reviewed Zaad posts scheduled for today.

Required GitHub Actions secrets:
  FB_PAGE_ID, FB_PAGE_ACCESS_TOKEN
  IG_USER_ID, META_ACCESS_TOKEN, SOCIAL_IMAGE_URL (public JPG/PNG)
  X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_TOKEN_SECRET
Optional variables:
  META_GRAPH_VERSION (default v21.0), SITE_URL
"""
import base64, hashlib, hmac, json, os, secrets, time, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CALENDAR = ROOT / "content" / "social-calendar.json"
STATE = ROOT / "content" / "published.json"
TZ = ZoneInfo("Africa/Cairo")


def request(url, data=None, headers=None, method=None):
    payload = None if data is None else urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=payload, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=35) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


def oauth_header(url, body):
    params = {
        "oauth_consumer_key": os.environ["X_API_KEY"],
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": os.environ["X_ACCESS_TOKEN"],
        "oauth_version": "1.0",
    }
    all_params = sorted((urllib.parse.quote(k, safe=""), urllib.parse.quote(str(v), safe=""))
                        for k, v in {**params, **body}.items())
    normalized = "&".join(f"{k}={v}" for k, v in all_params)
    base = "&".join(["POST", urllib.parse.quote(url, safe=""), urllib.parse.quote(normalized, safe="")])
    key = urllib.parse.quote(os.environ["X_API_SECRET"], safe="") + "&" + urllib.parse.quote(os.environ["X_ACCESS_TOKEN_SECRET"], safe="")
    params["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{urllib.parse.quote(k, safe="")}="{urllib.parse.quote(str(v), safe="~")}"' for k, v in sorted(params.items()))


def publish_facebook(text):
    page_id = os.environ["FB_PAGE_ID"]
    token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    version = os.getenv("META_GRAPH_VERSION", "v21.0")
    request(f"https://graph.facebook.com/{version}/{page_id}/feed", {"message": text, "access_token": token})


def publish_instagram(text):
    user_id = os.environ["IG_USER_ID"]
    token = os.environ["META_ACCESS_TOKEN"]
    image_url = os.environ["SOCIAL_IMAGE_URL"]
    version = os.getenv("META_GRAPH_VERSION", "v21.0")
    created = request(f"https://graph.facebook.com/{version}/{user_id}/media",
                      {"image_url": image_url, "caption": text, "access_token": token})
    request(f"https://graph.facebook.com/{version}/{user_id}/media_publish",
            {"creation_id": created["id"], "access_token": token})


def publish_x(text):
    url = "https://api.x.com/2/tweets"
    body = {"text": text}
    request(url, body, {"Authorization": oauth_header(url, body), "Content-Type": "application/json"}, "POST")


def main():
    today = datetime.now(TZ).date().isoformat()
    calendar = json.loads(CALENDAR.read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"published": {}}
    done = state.setdefault("published", {})
    due = [p for p in calendar.get("posts", [])
           if p.get("scheduled_date") == today and p.get("status") == "approved" and p.get("id") not in done]
    if not due:
        print(f"No approved posts due on {today}.")
        return
    for post in due:
        text = post["text"].strip() + "\n\n" + post["source"].strip() + "\n\n#زاد #وعي_إسلامي"
        results = []
        errors = []
        for name, fn, required in [
            ("facebook", publish_facebook, ("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")),
            ("instagram", publish_instagram, ("IG_USER_ID", "META_ACCESS_TOKEN", "SOCIAL_IMAGE_URL")),
            ("x", publish_x, ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")),
        ]:
            if not all(os.getenv(k) for k in required):
                print(f"Skipping {name}: credentials not configured.")
                continue
            try:
                fn(text)
                results.append(name)
                print(f"Published {post['id']} to {name}.")
            except Exception as exc:
                errors.append(f"{name}: {exc}")
                print(f"Failed {post['id']} on {name}: {exc}")
        if results:
            done[post["id"]] = {"date": today, "platforms": results, "errors": errors}
        if errors and not results:
            raise RuntimeError("No platform accepted the post: " + "; ".join(errors))
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
