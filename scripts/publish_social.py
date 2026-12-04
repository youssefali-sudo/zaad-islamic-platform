#!/usr/bin/env python3
"""Publish only pre-reviewed Zaad posts scheduled for the current Cairo date."""
import base64, hashlib, hmac, json, os, secrets, time, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CALENDAR = ROOT / "content" / "social-calendar.json"
STATE = ROOT / "content" / "published.json"
TZ = ZoneInfo("Africa/Cairo")


def request(url, data=None, headers=None, method=None, json_body=False):
    headers = dict(headers or {})
    if data is None:
        payload = None
    elif json_body:
        payload = json.dumps(data, ensure_ascii=False).encode()
        headers.setdefault("Content-Type", "application/json")
    else:
        payload = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=payload, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=35) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


def oauth_header(url):
    params = {
        "oauth_consumer_key": os.environ["X_API_KEY"],
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": os.environ["X_ACCESS_TOKEN"],
        "oauth_version": "1.0",
    }
    normalized = "&".join(
        f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(v, safe='')}"
        for k, v in sorted(params.items())
    )
    base = "&".join(["POST", urllib.parse.quote(url, safe=""), urllib.parse.quote(normalized, safe="")])
    key = urllib.parse.quote(os.environ["X_API_SECRET"], safe="") + "&" + urllib.parse.quote(os.environ["X_ACCESS_TOKEN_SECRET"], safe="")
    params["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(
        f'{urllib.parse.quote(k, safe="")}="{urllib.parse.quote(str(v), safe="~")}"'
        for k, v in sorted(params.items())
    )


def publish_facebook(text):
    version = (os.getenv("META_GRAPH_VERSION") or "v21.0")
    request(f"https://graph.facebook.com/{version}/{os.environ['FB_PAGE_ID']}/feed",
            {"message": text, "access_token": os.environ["FB_PAGE_ACCESS_TOKEN"]})


def publish_instagram(text):
    version = os.getenv("META_GRAPH_VERSION", "v21.0")
    user_id, token = os.environ["IG_USER_ID"], os.environ["META_ACCESS_TOKEN"]
    created = request(f"https://graph.facebook.com/{version}/{user_id}/media",
                      {"image_url": os.environ["SOCIAL_IMAGE_URL"], "caption": text, "access_token": token})
    request(f"https://graph.facebook.com/{version}/{user_id}/media_publish",
            {"creation_id": created["id"], "access_token": token})


def publish_x(text):
    url = "https://api.x.com/2/tweets"
    request(url, {"text": text}, {"Authorization": oauth_header(url)}, "POST", json_body=True)


def main():
    today = datetime.now(TZ).date().isoformat()
    calendar = json.loads(CALENDAR.read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"published": {}}
    history = state.setdefault("published", {})
    due = [p for p in calendar.get("posts", [])
           if p.get("scheduled_date") == today and p.get("status") == "approved"]
    if not due:
        print(f"No approved posts due on {today}.")
        return

    configured = [
        ("facebook", publish_facebook, ("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")),
        ("instagram", publish_instagram, ("IG_USER_ID", "META_ACCESS_TOKEN", "SOCIAL_IMAGE_URL")),
        ("x", publish_x, ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")),
    ]
    for post in due:
        post_id = post["id"]
        record = history.setdefault(post_id, {"date": today, "platforms": {}})
        caption = post["text"].strip() + "\n\n" + post["source"].strip() + "\n\n#زاد #وعي_إسلامي"
        for name, publish, required in configured:
            if name in record["platforms"]:
                continue
            if not all(os.getenv(key) for key in required):
                print(f"Skipping {name}: credentials not configured.")
                continue
            try:
                publish(caption)
                record["platforms"][name] = {"status": "published", "at": datetime.now(TZ).isoformat()}
                print(f"Published {post_id} to {name}.")
                STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception as exc:
                record["platforms"][name] = {"status": "failed", "error": str(exc)[:500]}
                STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                raise RuntimeError(f"Publishing {post_id} to {name} failed: {exc}") from exc


if __name__ == "__main__":
    main()
