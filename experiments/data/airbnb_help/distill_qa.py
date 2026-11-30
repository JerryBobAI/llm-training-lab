#!/usr/bin/env python3
"""Distill Airbnb help articles into SFT QA pairs (minimind jsonl format).

Reads raw/*.md -> asks deepseek-chat for 3-6 QA pairs per article ->
writes sft_qa.jsonl: {"conversations": [{"role": "user", ...}, {"role": "assistant", ...}]}
Resume-safe: qa_done.txt tracks processed article ids.
"""
import concurrent.futures as cf
import json
import os
import re
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
OUT_JSONL = os.path.join(HERE, "sft_qa.jsonl")
DONE = os.path.join(HERE, "qa_done.txt")
FAIL = os.path.join(HERE, "qa_fail.txt")

CONF = json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]
API_BASE = CONF["OPENAI_API_BASE"].rstrip("/")
API_KEY = CONF["OPENAI_API_KEY"]
MODEL = CONF.get("OPENAI_MODEL", "deepseek-chat")
WORKERS = 4

SYSTEM = (
    "你是数据工程师，任务是把爱彼迎帮助中心的文章蒸馏成客服训练问答对。\n"
    "要求：\n"
    "1. 每篇文章产出 3-6 条 QA 对，覆盖文章的核心政策点\n"
    "2. user 的问法要像真实客户随口问（口语化、简短、可以带场景，如\"订的房子有 problem 怎么退钱\"\"房东不回消息我咋办\"），不要照抄标题\n"
    "3. assistant 的回答是标准客服口径：准确引用文章里的政策细节（数字、时限、条件），语气专业友善，80-200字，不编造文章没有的政策\n"
    "4. 只输出 JSON 数组，格式: [{\"q\": \"...\", \"a\": \"...\"}, ...]，不要任何其他文字"
)

_done_lock = __import__("threading").Lock()


def ask(article_text):
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"文章正文：\n\n{article_text}"},
        ],
        "temperature": 0.3,
        "max_tokens": 2000,
    }).encode()
    req = urllib.request.Request(
        f"{API_BASE}/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {API_KEY}"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                content = json.load(r)["choices"][0]["message"]["content"]
            m = re.search(r"\[[\s\S]*\]", content)
            pairs = json.loads(m.group(0))
            return [(p["q"].strip(), p["a"].strip()) for p in pairs
                    if isinstance(p, dict) and p.get("q") and p.get("a")]
        except Exception as e:
            if attempt == 1:
                raise e
            time.sleep(2)
    return []


def load_frontmatter(text):
    m = re.match(r"---\n([\s\S]*?)\n---\n([\s\S]*)", text)
    if not m:
        return "", text
    meta, body = m.group(1), m.group(2)
    tm = re.search(r"title: (.*)", meta)
    return (tm.group(1).strip() if tm else ""), body


def process(path):
    aid = os.path.basename(path)[8:-3]
    text = open(path, encoding="utf-8").read()
    title, body = load_frontmatter(text)
    content = f"标题：{title}\n\n{body.strip()}"
    try:
        pairs = ask(content)
    except Exception as e:
        with _done_lock:
            open(FAIL, "a").write(f"{aid}: {e}\n")
        return aid, "fail", 0
    lines = [json.dumps({"conversations": [
        {"role": "user", "content": q},
        {"role": "assistant", "content": a},
    ]}, ensure_ascii=False) for q, a in pairs]
    if lines:
        with _done_lock:
            with open(OUT_JSONL, "a") as f:
                f.write("\n".join(lines) + "\n")
            open(DONE, "a").write(aid + "\n")
    return aid, "ok", len(pairs)


def main():
    done_ids = set()
    if os.path.isfile(DONE):
        done_ids = set(open(DONE).read().split())
    files = sorted(os.path.join(RAW, f) for f in os.listdir(RAW)
                   if f.endswith(".md") and f[8:-3] not in done_ids)
    total_qa = sum(1 for _ in open(OUT_JSONL)) if os.path.isfile(OUT_JSONL) else 0
    print(f"todo: {len(files)} articles, existing qa: {total_qa}")
    ok = fail = 0
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for aid, status, n in ex.map(process, files):
            if status == "fail":
                fail += 1
            else:
                ok += 1
                total_qa += n
            if (ok + fail) % 100 == 0:
                print(f"  {ok + fail}/{len(files)} done, fail {fail}, qa {total_qa}")
    print(f"finished. ok {ok}, fail {fail}, total qa: {total_qa}")


if __name__ == "__main__":
    main()
