#!/usr/bin/env python3
"""Clean X dialogs locally (no LLM needed - real dialogs are already input/output pairs).

Output:
  dialogs_clean.jsonl  - cleaned conversation pairs
  sft_x.jsonl          - minimind SFT format {"conversations": [...]}
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))


def clean_text(t):
    t = re.sub(r"@\w+", "", t)              # strip @mentions
    t = re.sub(r"https?://\S+", "", t)      # strip links
    t = re.sub(r"\s+", " ", t).strip()
    return t


def main():
    pairs = [json.loads(l) for l in open(os.path.join(HERE, "dialogs_raw.jsonl"))]
    seen = set()
    clean = []
    for p in pairs:
        c, o = clean_text(p["customer"]["text"]), clean_text(p["official"]["text"])
        if len(c) < 15 or len(o) < 20:      # too short to be a real dialog
            continue
        if len(c) > 600 or len(o) > 800:    # truncated / bloated
            continue
        key = (c[:80], o[:80])
        if key in seen:
            continue
        seen.add(key)
        clean.append({**p, "customer_text": c, "official_text": o})

    with open(os.path.join(HERE, "dialogs_clean.jsonl"), "w") as f:
        for p in clean:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    with open(os.path.join(HERE, "sft_x.jsonl"), "w") as f:
        for p in clean:
            f.write(json.dumps({"conversations": [
                {"role": "user", "content": p["customer_text"]},
                {"role": "assistant", "content": p["official_text"]},
            ]}, ensure_ascii=False) + "\n")

    langs = {}
    for p in clean:
        langs[p["lang"]] = langs.get(p["lang"], 0) + 1
    print(f"raw {len(pairs)} -> clean {len(clean)} ({len(pairs)-len(clean)} dropped)")
    print("langs:", dict(sorted(langs.items(), key=lambda x: -x[1])))


if __name__ == "__main__":
    main()
