#!/usr/bin/env python3
"""Fetch airbnb.tech blog posts -> raw markdown layer.

Phase 1: enumerate post URLs from /blog/ + /blog/page/N/ (WordPress, stop at 404)
Phase 2: fetch each post, extract h1 + main content -> raw/<slug>.md

Resume-safe: skips slugs already on disk.
"""
import html
import json
import os
import re
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
SLEEP = 0.6
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

os.makedirs(RAW, exist_ok=True)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def strip_tags(s):
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|div|li|h[1-6]|blockquote|pre)>", "\n\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "- ", s, flags=re.I)
    s = re.sub(r"<h1[^>]*>", "\n# ", s, flags=re.I)
    s = re.sub(r"<h2[^>]*>", "\n## ", s, flags=re.I)
    s = re.sub(r"<h3[^>]*>", "\n### ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def enumerate_posts():
    """walk /blog/ pagination until 404, collect post urls."""
    urls = set()
    page = 1
    while True:
        url = "https://airbnb.tech/blog/" if page == 1 else f"https://airbnb.tech/blog/page/{page}/"
        try:
            h = get(url)
        except Exception:
            break
        found = set(re.findall(r'href="(https://airbnb\.tech/[a-z-]+/[a-z0-9-]+/)"', h))
        new = found - urls
        urls |= found
        print(f"  page {page}: +{len(new)} (total {len(urls)})")
        if not new:
            break
        page += 1
        time.sleep(SLEEP)
    urls = {u for u in urls if not u.endswith("airbnb.tech/blog/")}
    return sorted(urls)


def slug_of(url):
    return url.rstrip("/").split("/")[-1]


def fetch_post(url):
    h = get(url)
    m = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
    title = strip_tags(m.group(1)) if m else slug_of(url)
    # main content: take everything between </h1> and footer-ish markers
    body_start = m.end() if m else 0
    cut_at = len(h)
    for marker in ["</footer>", "class=\"site-footer", "Related posts", "Share this"]:
        i = h.find(marker)
        if i != -1:
            cut_at = min(cut_at, i)
    body = strip_tags(h[body_start:cut_at])
    return f"# {title}\n\nsource: {url}\n\n{body}\n"


def main():
    posts = enumerate_posts()
    print(f"enumerate done: {len(posts)} posts")
    ok = fail = 0
    for u in posts:
        path = os.path.join(RAW, slug_of(u) + ".md")
        if os.path.isfile(path) and os.path.getsize(path) > 500:
            ok += 1
            continue
        try:
            md = fetch_post(u)
            if len(md) < 500:
                raise ValueError(f"too short: {len(md)}")
            open(path, "w").write(md)
            ok += 1
        except Exception as e:
            print(f"  {slug_of(u)} FAIL: {e}")
            fail += 1
        time.sleep(SLEEP)
    print(f"fetch done: ok {ok}, fail {fail}")


if __name__ == "__main__":
    main()
