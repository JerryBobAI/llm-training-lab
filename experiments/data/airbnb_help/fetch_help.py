#!/usr/bin/env python3
"""Fetch all Airbnb CN help-center articles -> markdown corpus for LoRA SFT.

Pipeline: enumerate article ids (all-topics + topic pages + article cross-links)
-> fetch each -> extract og:title + SSR body -> save one .md per article.
Polite crawling: sequential with sleep, normal UA.
"""
import concurrent.futures as cf
import html as htmllib
import os
import re
import subprocess
import time

BASE = "https://www.airbnb.cn"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
SLEEP = 0.3

os.makedirs(OUT, exist_ok=True)


def curl(url):
    r = subprocess.run(
        ["curl", "-sL", "--max-time", "30", "-H", f"User-Agent: {UA}",
         "-H", "Accept-Language: zh-CN,zh;q=0.9", url],
        capture_output=True, text=True, errors="replace")
    return r.stdout


def strip_noise(s):
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


def clean_title(t):
    t = strip_noise(t)
    for suffix in (" - 爱彼迎帮助中心",):
        if t.endswith(suffix):
            t = t[: -len(suffix)]
    return t


def extract(html):
    """Return (title, markdown_body). Body from SSR section headings + paragraphs."""
    m = re.search(r'og:title" content="([^"]+)"', html)
    title = clean_title(m.group(1)) if m else ""
    body = html.split("</head>", 1)[-1]
    body = re.sub(r"<script[\s\S]*?</script>", " ", body)
    body = re.sub(r"<style[\s\S]*?</style>", " ", body)
    # structural tags -> markdown-ish markers
    body = re.sub(r'<h1[^>]*>', "\n# ", body)
    body = re.sub(r'<h2[^>]*>', "\n\n## ", body)
    body = re.sub(r'<h3[^>]*>', "\n\n### ", body)
    body = re.sub(r'<li[^>]*>', "\n- ", body)
    body = re.sub(r'</(p|div|ul|ol|h[1-6])>', "\n", body)
    body = re.sub(r"<br[^>]*>", "\n", body)
    body = re.sub(r"<[^>]+>", "", body)
    text = strip_noise(htmllib.unescape(body))
    # head trim: body starts at the h1 carrying the article title
    start = text.find(f"# {title}") if title else -1
    if start > 0:
        text = text[start:]
    # tail trim at the earliest noise marker (helpful-vote, related, footer)
    cuts = [text.find(m) for m in ("这些信息有帮助吗", "相关文章", "登录或注册", "网站页脚")]
    cuts = [c for c in cuts if c > 0]
    if cuts:
        text = text[: min(cuts)]
    return title, text


def fetch_one(aid):
    path = os.path.join(OUT, f"article_{aid}.md")
    if os.path.isfile(path) and os.path.getsize(path) > 200:
        html = None
    else:
        html = curl(f"{BASE}/help/article/{aid}")
        time.sleep(SLEEP)
    if not html:
        return aid, None, []
    title, text = extract(html)
    text = text.replace("�", "")  # truncated multi-byte chars from curl
    if len(text) < 40:
        return aid, "skip", []
    with open(path, "w", encoding="utf-8") as f:
        f.write("---\n")
        f.write(f"source: {BASE}/help/article/{aid}\n")
        f.write(f"article_id: {aid}\n")
        f.write(f"title: {title}\n")
        f.write("---\n\n")
        f.write(text.strip() + "\n")
    linked = set(re.findall(r"/help/article/(\d+)", html))
    return aid, "ok", linked


def main():
    print("[1/3] enumerating article ids ...")
    ids = set(re.findall(r"/help/article/(\d+)", curl(f"{BASE}/help/all-topics")))
    topics = sorted(set(re.findall(r"/help/topic/(\d+)", curl(f"{BASE}/help/all-topics"))))
    print(f"    seed ids: {len(ids)}, topics: {len(topics)}")
    for t in topics:
        h = curl(f"{BASE}/help/topic/{t}")
        new = set(re.findall(r"/help/article/(\d+)", h))
        ids |= new
        print(f"    topic {t}: +{len(new)}")
        time.sleep(SLEEP)
    print(f"    total after topics: {len(ids)}")

    print("[2/3] fetching articles (round 1) ...")
    all_linked = set()
    done = set()
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for aid, status, linked in ex.map(fetch_one, sorted(ids)):
            done.add(aid)
            all_linked.update(linked)
            if status not in ("ok", None):
                print(f"    {aid}: {status}")
    print(f"    fetched ok: {len(done)}")

    # round 2: cross-linked articles not yet captured
    fresh = all_linked - ids
    if fresh:
        print(f"[3/3] round 2 from cross-links: {len(fresh)} new")
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            for aid, status, _ in ex.map(fetch_one, sorted(fresh)):
                done.add(aid)
    print(f"done. total files: {len([f for f in os.listdir(OUT) if f.endswith('.md')])}")


if __name__ == "__main__":
    main()
