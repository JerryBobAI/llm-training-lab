#!/usr/bin/env python3
"""Fetch @AirbnbHelp X/Twitter replies timeline via TikHub -> real customer-service dialogs.

Phase 1: paginated timeline fetch -> raw_pages/page_NNN.json (raw layer, kept forever)
Phase 2: local assembly -> dialogs_raw.jsonl (conversation pairs: official reply + customer tweet)

Cost note: TikHub bills per request (~40 tweets/page). Default 30 pages.
Resume-safe: skips pages already on disk.
"""
import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw_pages")
OUT = os.path.join(HERE, "dialogs_raw.jsonl")
PAGES = int(os.environ.get("X_PAGES", "30"))
SLEEP = 1.2
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

os.makedirs(RAW, exist_ok=True)


def api(url):
    import json as _json
    tok = _json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]["TIKHUB_API_TOKEN"]
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {tok}", "User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return _json.load(r)


def fetch_timeline_pages():
    """Phase 1: pull timeline pages until cursor dies or PAGES reached."""
    cursor = ""
    got = 0
    for i in range(1, PAGES + 1):
        path = os.path.join(RAW, f"page_{i:03d}.json")
        if os.path.isfile(path) and os.path.getsize(path) > 1000:
            d = json.load(open(path))
            got += 1
            cursor = d.get("data", {}).get("next_cursor") or ""
            print(f"  page {i}: cached, cursor {'ok' if cursor else 'END'}")
            if not cursor:
                break
            continue
        url = ("https://api.tikhub.io/api/v1/twitter/web/fetch_user_tweet_replies"
               f"?screen_name=AirbnbHelp" + (f"&cursor={cursor}" if cursor else ""))
        try:
            d = api(url)
        except Exception as e:
            print(f"  page {i}: FAIL {e}")
            break
        json.dump(d, open(path, "w"), ensure_ascii=False)
        got += 1
        n = len(d.get("data", {}).get("timeline", []))
        cursor = d.get("data", {}).get("next_cursor") or ""
        print(f"  page {i}: {n} tweets, cursor {'ok' if cursor else 'END'}")
        if not cursor or n == 0:
            break
        time.sleep(SLEEP)
    print(f"phase1 done: {got} pages on disk")
    return got


def load_all_tweets():
    seen = {}
    for f in sorted(os.listdir(RAW)):
        if not f.endswith(".json"):
            continue
        d = json.load(open(os.path.join(RAW, f)))
        for t in d.get("data", {}).get("timeline", []):
            seen[t["tweet_id"]] = t
    return seen


def assemble_dialogs(tweets):
    """Phase 2: pair official replies with customer tweets via conversation_id / in_reply_to."""
    by_id = tweets
    official = [t for t in tweets.values()
                if (t.get("author") or {}).get("screen_name", "").lower() == "airbnbhelp"
                and t.get("in_reply_to_status_id_str")]
    pairs, orphan = [], 0
    for o in official:
        parent = by_id.get(o["in_reply_to_status_id_str"])
        if parent is None:
            # same conversation fallback
            cands = [t for t in tweets.values()
                     if t.get("conversation_id") == o.get("conversation_id")
                     and t["tweet_id"] != o["tweet_id"]
                     and (t.get("author") or {}).get("screen_name", "").lower() != "airbnbhelp"]
            parent = cands[0] if cands else None
        if parent is None:
            orphan += 1
            continue
        pairs.append({
            "conversation_id": o.get("conversation_id"),
            "customer_tweet_id": parent["tweet_id"],
            "customer": {"screen_name": (parent.get("author") or {}).get("screen_name"),
                         "text": (parent.get("text") or "").strip()},
            "official": {"tweet_id": o["tweet_id"],
                         "text": (o.get("text") or "").strip()},
            "lang": o.get("lang"),
            "created_at": o.get("created_at"),
        })
    with open(OUT, "w") as f:
        for p in pairs:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(f"phase2 done: official replies {len(official)}, dialogs {len(pairs)}, orphan {orphan}")
    return pairs


if __name__ == "__main__":
    n = fetch_timeline_pages()
    tweets = load_all_tweets()
    print(f"unique tweets: {len(tweets)}")
    assemble_dialogs(tweets)
