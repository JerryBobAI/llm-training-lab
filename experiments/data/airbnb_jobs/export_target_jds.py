#!/usr/bin/env python3
"""Process raw Greenhouse JD JSON -> clean markdown files.

- processed/target_jds/ : Assistance Engineering + LLM fine-tuning related JDs
- processed/all_jobs_index.json : lightweight index of all 200 jobs
"""
import glob
import html
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
OUT = os.path.join(HERE, "processed")
os.makedirs(os.path.join(OUT, "target_jds"), exist_ok=True)

TARGET_KEYS = ["Assistance Engineering", "LLM Fine-tuning"]


def strip_html(h):
    # Greenhouse stores content HTML-escaped; unescape first (twice, just in case)
    h = html.unescape(html.unescape(h))
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"</(p|div|li|h[1-6]|ul|ol)>", "\n", h, flags=re.I)
    h = re.sub(r"<li[^>]*>", "- ", h, flags=re.I)
    h = re.sub(r"<h[1-6][^>]*>", "\n## ", h, flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    h = html.unescape(h)
    h = h.replace("\xa0", " ")
    h = re.sub(r"[ \t]+\n", "\n", h)
    h = re.sub(r"-\s*\n", "- ", h)      # <li> wrapping <p> leaves "-\n"
    h = re.sub(r"\n{3,}", "\n\n", h)
    return h.strip()


def main():
    index, target_count = [], 0
    for f in sorted(glob.glob(os.path.join(RAW, "job_*.json"))):
        d = json.load(open(f))
        title = d["title"].strip()
        loc = (d.get("location") or {}).get("name", "")
        index.append({"id": d["id"], "title": title, "location": loc,
                      "url": d.get("absolute_url"),
                      "published": (d.get("first_published") or "")[:10]})
        if not any(k.lower() in title.lower() for k in TARGET_KEYS):
            continue
        target_count += 1
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
        md = (f"# {title}\n\n- location: {loc}\n- published: {(d.get('first_published') or '')[:10]}\n"
              f"- url: {d.get('absolute_url')}\n\n---\n\n{strip_html(d.get('content',''))}\n")
        open(os.path.join(OUT, "target_jds", f"{d['id']}-{slug}.md"), "w").write(md)

    json.dump(index, open(os.path.join(OUT, "all_jobs_index.json"), "w"),
              ensure_ascii=False, indent=1)
    print(f"index: {len(index)} jobs; target JDs: {target_count}")


if __name__ == "__main__":
    main()
