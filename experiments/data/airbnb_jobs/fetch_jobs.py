#!/usr/bin/env python3
"""Fetch Airbnb job postings from Greenhouse ATS public API -> raw layer.

Phase 1: jobs list -> raw/jobs_list.json
Phase 2: per-job detail (full JD HTML in `content`) -> raw/job_{id}.json

Resume-safe: skips job files already on disk. Public API, no auth.
"""
import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
SLEEP = 0.4
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

os.makedirs(RAW, exist_ok=True)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def main():
    # phase 1: list
    list_path = os.path.join(RAW, "jobs_list.json")
    d = json.loads(get("https://boards-api.greenhouse.io/v1/boards/airbnb/jobs"))
    json.dump(d, open(list_path, "w"), ensure_ascii=False, indent=1)
    jobs = d["jobs"]
    print(f"list: {len(jobs)} jobs")

    # phase 2: details
    ok = fail = 0
    for j in jobs:
        jid = j["id"]
        path = os.path.join(RAW, f"job_{jid}.json")
        if os.path.isfile(path) and os.path.getsize(path) > 200:
            ok += 1
            continue
        try:
            txt = get(f"https://boards-api.greenhouse.io/v1/boards/airbnb/jobs/{jid}?questions=false")
            json.loads(txt)  # validate before persist
            open(path, "w").write(txt)
            ok += 1
        except Exception as e:
            print(f"  job {jid} FAIL: {e}")
            fail += 1
        time.sleep(SLEEP)
    print(f"details done: ok {ok}, fail {fail}")


if __name__ == "__main__":
    main()
