#!/usr/bin/env python3
"""Step 1 of ICA replication: transform help articles into ICA pseudocode.

Replicates the idea of arXiv:2510.10331 (Airbnb COLING 2025): reformat policies
into Intent / Contexts / Actions structure. Airbnb's internal pipeline uses
HTML parsing + a binary classifier; we use an LLM call directly - same idea,
simpler engineering (that trade-off is itself an interview talking point).

Output: raw_ica/<aid>.ica.json  {"ica": "...pseudocode...", "action_map": {...}}
Resume-safe via ica_done.txt.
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
OUT_DIR = os.path.join(HERE, "raw_ica")
DONE = os.path.join(HERE, "ica_done.txt")
FAIL = os.path.join(HERE, "ica_fail.txt")
MAX_CHARS = 8000

CONF = json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]
API_BASE = CONF["OPENAI_API_BASE"].rstrip("/")
API_KEY = CONF["OPENAI_API_KEY"]
MODEL = CONF.get("OPENAI_MODEL", "deepseek-chat")
WORKERS = 2

SYSTEM = (
    "你是知识工程师，把爱彼迎帮助中心文章转换成 ICA 伪代码（Intent, Contexts, Actions），"
    "这是 Airbnb COLING 2025 论文提出的 LLM 友好知识表示格式。\n"
    "规则：\n"
    "1. Intent：客户带着什么意图来找客服（一句话）\n"
    "2. Contexts：决定走不同分支的条件（编号 C1/C2/...，覆盖文章里的关键条件分支：时限、证据、订单状态等）\n"
    "3. Actions：每个条件分支对应的客服行动（编号数字），内容是给客服的指令，含政策细节（数字、时限、金额）\n"
    "4. 文章里没有的条件不要编造\n"
    '只输出 JSON：{"intent": "...", "contexts": {"C1": "...", ...}, '
    '"actions": {"1": "...", ...}}，不要其他文字'
)

_lock = threading.Lock()


def ask(article_text):
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"文章正文：\n\n{article_text}"},
        ],
        "temperature": 0.2,
        "max_tokens": 1500,
    }).encode()
    req = urllib.request.Request(
        f"{API_BASE}/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {API_KEY}"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                content = json.load(r)["choices"][0]["message"]["content"]
            m = re.search(r"\{[\s\S]*\}", content)
            d = json.loads(m.group(0))
            if not (d.get("intent") and d.get("contexts") and d.get("actions")):
                raise ValueError("missing ICA fields")
            return d
        except Exception as e:
            if attempt == 1:
                raise e
            time.sleep(2)


def process(path):
    aid = os.path.basename(path)[8:-3]
    text = open(path, encoding="utf-8").read()
    # strip frontmatter title
    m = re.match(r"---\n([\s\S]*?)\n---\n([\s\S]*)", text)
    title = ""
    if m:
        tm = re.search(r"title: (.*)", m.group(1))
        title = tm.group(1).strip() if tm else ""
        text = m.group(2)
    content = f"标题：{title}\n\n{text.strip()[:MAX_CHARS]}"
    try:
        ica = ask(content)
    except Exception as e:
        with _lock:
            open(FAIL, "a").write(f"{aid}: {e}\n")
        return aid, "fail"
    os.makedirs(OUT_DIR, exist_ok=True)
    with _lock:
        json.dump(ica, open(os.path.join(OUT_DIR, f"{aid}.ica.json"), "w"),
                  ensure_ascii=False, indent=1)
        open(DONE, "a").write(aid + "\n")
    return aid, "ok"


def main():
    done_ids = set()
    if os.path.isfile(DONE):
        done_ids = set(open(DONE).read().split())
    files = sorted(os.path.join(RAW, f) for f in os.listdir(RAW)
                   if f.endswith(".md") and f[8:-3] not in done_ids)
    print(f"todo: {len(files)} articles", flush=True)
    ok = fail = 0
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for aid, status in ex.map(process, files):
            ok += status == "ok"
            fail += status == "fail"
            if (ok + fail) % 100 == 0:
                print(f"  {ok + fail}/{len(files)}, fail {fail}", flush=True)
    print(f"finished. ok {ok}, fail {fail}", flush=True)


if __name__ == "__main__":
    main()
