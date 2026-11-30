#!/usr/bin/env python3
"""Distill airbnb.tech blog posts into Chinese engineering-practice QA pairs.

Reads raw/*.md -> asks deepseek-chat for 3-5 QA pairs per post ->
writes sft_qa.jsonl (minimind format). Resume-safe via qa_done.txt.
"""
import concurrent.futures as cf
import json
import os
import re
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
OUT_JSONL = os.path.join(HERE, "sft_qa.jsonl")
DONE = os.path.join(HERE, "qa_done.txt")
FAIL = os.path.join(HERE, "qa_fail.txt")
MAX_CHARS = 30000

CONF = json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]
API_BASE = CONF["OPENAI_API_BASE"].rstrip("/")
API_KEY = CONF["OPENAI_API_KEY"]
MODEL = CONF.get("OPENAI_MODEL", "deepseek-chat")
WORKERS = 4

SYSTEM = (
    "你是数据工程师，任务是把 Airbnb 技术博客蒸馏成中文工程实践问答对，用于训练客服 AI 工程师的知识库。\n"
    "要求：\n"
    "1. 每篇文章产出 3-5 条 QA 对，覆盖文章的核心技术点（架构、模型选型、数据、评测、踩坑、效果数字）\n"
    "2. user 的问法像面试官或工程师自然提问（如\"爱彼迎搜索为什么用向量检索而不是倒排索引\"\"他们的 LLM 评测怎么做的\"），不要照抄标题\n"
    "3. assistant 用中文回答，保留关键英文术语（如 Embedding、RAG、IVR），准确引用文章里的数字和细节，120-300字，不编造文章没有的内容\n"
    "4. 只输出 JSON 数组，格式: [{\"q\": \"...\", \"a\": \"...\"}, ...]，不要任何其他文字"
)

_lock = threading.Lock()


def ask(post_text):
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"博客正文：\n\n{post_text}"},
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
            with urllib.request.urlopen(req, timeout=120) as r:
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


def process(path):
    slug = os.path.basename(path)[:-3]
    text = open(path, encoding="utf-8").read()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n[后文截断]"
    try:
        pairs = ask(text)
    except Exception as e:
        with _lock:
            open(FAIL, "a").write(f"{slug}: {e}\n")
        return slug, "fail", 0
    lines = [json.dumps({"conversations": [
        {"role": "user", "content": q},
        {"role": "assistant", "content": a},
    ]}, ensure_ascii=False) for q, a in pairs]
    if lines:
        with _lock:
            with open(OUT_JSONL, "a") as f:
                f.write("\n".join(lines) + "\n")
            open(DONE, "a").write(slug + "\n")
    return slug, "ok", len(pairs)


def main():
    done_ids = set()
    if os.path.isfile(DONE):
        done_ids = set(open(DONE).read().split())
    files = sorted(os.path.join(RAW, f) for f in os.listdir(RAW)
                   if f.endswith(".md") and f[:-3] not in done_ids)
    total_qa = sum(1 for _ in open(OUT_JSONL)) if os.path.isfile(OUT_JSONL) else 0
    print(f"todo: {len(files)} posts, existing qa: {total_qa}", flush=True)
    ok = fail = 0
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for slug, status, n in ex.map(process, files):
            if status == "fail":
                fail += 1
            else:
                ok += 1
                total_qa += n
            if (ok + fail) % 10 == 0:
                print(f"  {ok + fail}/{len(files)} done, fail {fail}, qa {total_qa}", flush=True)
    print(f"finished. ok {ok}, fail {fail}, total qa: {total_qa}", flush=True)


if __name__ == "__main__":
    main()
