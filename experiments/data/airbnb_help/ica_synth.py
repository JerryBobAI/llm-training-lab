#!/usr/bin/env python3
"""Step 2 of ICA replication: synthesize SFT QA pairs from ICA pseudocode.

Key difference vs flat QA (sft_qa.jsonl): questions are bound to specific
Context branches, answers cite the corresponding Action - so training data
inherits the conditional structure instead of article prose.

Output: sft_qa_ica.jsonl (minimind format). Resume-safe via synth_done.txt.
"""
import concurrent.futures as cf
import json
import os
import re
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ICA_DIR = os.path.join(HERE, "raw_ica")
OUT_JSONL = os.path.join(HERE, "sft_qa_ica.jsonl")
DONE = os.path.join(HERE, "synth_done.txt")
FAIL = os.path.join(HERE, "synth_fail.txt")

CONF = json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]
API_BASE = CONF["OPENAI_API_BASE"].rstrip("/")
API_KEY = CONF["OPENAI_API_KEY"]
MODEL = CONF.get("OPENAI_MODEL", "deepseek-chat")
WORKERS = 2

SYSTEM = (
    "你是数据工程师，从 ICA 结构化知识（Intent, Contexts, Actions）合成客服训练问答对。\n"
    "要求：\n"
    "1. 产出 2-4 条 QA 对，每条绑定一个具体 Context 分支（如\"超过48小时怎么办\"\"用手机怎么查\"）\n"
    "2. user 的问法像真实客户随口问，口语化，可以带场景\n"
    "3. assistant 的回答严格基于对应 Action 的内容（含政策数字、时限），语气专业友善，80-200字\n"
    "4. 不同 Context 分支对应不同答案，体现条件差异\n"
    "5. 只输出 JSON 数组 [{\"q\": \"...\", \"a\": \"...\"}, ...]，不要其他文字"
)

_lock = threading.Lock()


def ask(ica):
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "ICA 知识：\n" + json.dumps(ica, ensure_ascii=False)},
        ],
        "temperature": 0.3,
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
            m = re.search(r"\[[\s\S]*\]", content)
            pairs = json.loads(m.group(0))
            return [(p["q"].strip(), p["a"].strip()) for p in pairs
                    if isinstance(p, dict) and p.get("q") and p.get("a")]
        except Exception as e:
            if attempt == 1:
                raise e
            time.sleep(2)


def process(path):
    aid = os.path.basename(path)[:-9]
    ica = json.load(open(path))
    try:
        pairs = ask(ica)
    except Exception as e:
        with _lock:
            open(FAIL, "a").write(f"{aid}: {e}\n")
        return aid, "fail", 0
    lines = [json.dumps({"conversations": [
        {"role": "user", "content": q},
        {"role": "assistant", "content": a},
    ]}, ensure_ascii=False) for q, a in pairs]
    if lines:
        with _lock:
            with open(OUT_JSONL, "a") as f:
                f.write("\n".join(lines) + "\n")
            open(DONE, "a").write(aid + "\n")
    return aid, "ok", len(pairs)


def main():
    done_ids = set()
    if os.path.isfile(DONE):
        done_ids = set(open(DONE).read().split())
    files = sorted(os.path.join(ICA_DIR, f) for f in os.listdir(ICA_DIR)
                   if f.endswith(".ica.json") and f[:-9] not in done_ids)
    total = sum(1 for _ in open(OUT_JSONL)) if os.path.isfile(OUT_JSONL) else 0
    print(f"todo: {len(files)} ICA, existing qa: {total}", flush=True)
    ok = fail = 0
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for aid, status, n in ex.map(process, files):
            ok += status == "ok"
            fail += status == "fail"
            total += n
            if (ok + fail) % 100 == 0:
                print(f"  {ok + fail}/{len(files)}, fail {fail}, qa {total}", flush=True)
    print(f"finished. ok {ok}, fail {fail}, total qa: {total}", flush=True)


if __name__ == "__main__":
    main()
