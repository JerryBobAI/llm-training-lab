#!/usr/bin/env python3
"""Learning console server: three-route LLM training lab.

Static files from dashboard/  +  tiny JSON API:
  GET  /api/status  -> training processes, latest log tail, snapshot count, job state
  POST /api/run     -> launch a whitelisted job (body: {"key": "..."}), 409 if busy
  GET  /api/joblog  -> tail of a job's log file (?key=...)
  GET  /api/notes   -> raw lab_notes.md

Bound to 127.0.0.1 only. Run:  python3 serve.py
"""
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8790
ROOT = os.path.dirname(os.path.abspath(__file__))            # ~/Projects/llm-training-lab/experiments
STATIC = os.path.join(ROOT, "dashboard")
VENV_PY = os.path.expanduser("~/Projects/llm-training-lab/.venv/bin/python")
TRAIN_LOG = os.path.join(ROOT, "logs", "pretrain_run1.log")
NOTES = os.path.join(ROOT, "lab_notes.md")
LOG_DIR = os.path.join(ROOT, "logs")

NANOGPT = os.path.expanduser("~/Projects/nanogpt")
MLXLAB = os.path.expanduser("~/Projects/mlx-lab")
DATA_DIR_ = os.path.join(ROOT, "data")          # experiments/data —— Airbnb 三层语料库

# ── 数据档案注册表（data.html）：白名单 + 人工注释。count=int 为定稿写死，None=实时数 ──
DATASETS = [
    # 教材 · 预训练
    {"id": "shakespeare", "group": "教材 · 预训练", "name": "Shakespeare 字符级", "kind": "dir",
     "path": os.path.join(NANOGPT, "data/shakespeare_char"),
     "source": "Karpathy nanoGPT 官方入门数据", "use": "nanoGPT 复现教材：1MB 莎士比亚全集，65 字符词表「字母接龙」。10.65M 参数模型就是它喂出来的"},
     {"id": "tangshi", "group": "教材 · 预训练", "name": "唐诗字符级", "kind": "dir",
     "path": os.path.join(NANOGPT, "data/tangshi_char"),
     "source": "自备唐诗语料（24.5k tokens）", "use": "小语料过拟合标本：val 从 step 500 起一路恶化——「val 最优点在极早期」的实验证据"},
    {"id": "quantangshi", "group": "教材 · 预训练", "name": "全唐诗字符级", "kind": "dir",
     "path": os.path.join(NANOGPT, "data/quantangshi_char"),
     "source": "自备全唐诗语料", "use": "大词表 loss 尺度实验：MPS bf16 中段必炸的五轮复现实证，最终 fp32 定稿"},
    {"id": "mm_pretrain", "group": "教材 · 预训练", "name": "minimind 预训练集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/pretrain_t2t_mini.jsonl", "count": 1270238,
     "source": "minimind 官方小规格语料", "use": "mini 底模教材：对话式短文本，学「下一个 token」的通用语言规律"},
    # 习题 · SFT
    {"id": "mm_sft_mini", "group": "习题 · SFT", "name": "minimind SFT 集（mini）", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/sft_t2t_mini.jsonl", "count": 905718,
     "source": "minimind 官方小规格指令数据", "use": "从「会接龙」到「会对话」的习题册"},
    {"id": "mm_sft_50k", "group": "习题 · SFT", "name": "minimind SFT 集（50k）", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/sft_50k.jsonl", "count": 50000,
     "source": "minimind 官方中规格指令数据", "use": "更大规格对照——数据量翻倍对 30M 小模型的边际收益实验"},
    {"id": "help_sft", "group": "习题 · SFT", "name": "Airbnb 帮助中心 QA", "kind": "jsonl",
     "path": os.path.join(DATA_DIR_, "airbnb_help/sft_qa.jsonl"),
     "source": "990 篇帮助文章 → distill_qa.py 蒸馏", "use": "「知识注入」主数据：把产品知识蒸成问答对（policy LoRA 的原料）"},
    {"id": "help_sft_ica", "group": "习题 · SFT", "name": "ICA 改写版 QA", "kind": "jsonl",
     "path": os.path.join(DATA_DIR_, "airbnb_help/sft_qa_ica.jsonl"),
     "source": "977 篇 ICA 改写文章 → 同管线蒸馏", "use": "知识表征对照实验：同一批 QA 换 ICA 表征重蒸，对照知识在参数里还是在表征里"},
    {"id": "tech_sft", "group": "习题 · SFT", "name": "Airbnb 工程博客 QA", "kind": "jsonl",
     "path": os.path.join(DATA_DIR_, "airbnb_tech/sft_qa.jsonl"),
     "source": "50 篇 Airbnb 技术博客 → 蒸馏", "use": "工程语调与领域词注入（embedding 检索演示也用它的领域词做暗号）"},
    {"id": "x_sft", "group": "习题 · SFT", "name": "Airbnb X 客服对话 SFT", "kind": "jsonl",
     "path": os.path.join(DATA_DIR_, "airbnb_x/sft_x.jsonl"),
     "source": "X 平台客服对话 → 清洗 → 改写", "use": "真实客服语调数据：510 条对话蒸成 SFT，学「怎么说话」而不是「说什么」"},
    # 对齐 · DPO / LoRA 专项
    {"id": "mm_dpo", "group": "对齐 · DPO/LoRA", "name": "minimind DPO 集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/dpo.jsonl", "count": 100,
     "source": "minimind 官方偏好数据", "use": "DPO 直通管线最小验证（chosen/rejected 成对）"},
    {"id": "dpo_airbnb_cs", "group": "对齐 · DPO/LoRA", "name": "客服安抚 DPO 对", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/dpo_airbnb_cs.jsonl", "count": 510,
     "source": "X 客服对话 → build_dpo_cs.py 构造", "use": "安抚型 LoRA 的偏好对：chosen=共情前置回答，rejected=冷冰冰正确回答"},
    {"id": "lora_policy", "group": "对齐 · DPO/LoRA", "name": "政策知识 LoRA 集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/lora_airbnb_policy.jsonl", "count": 5349,
     "source": "帮助中心 QA 分层筛选", "use": "六候选之一：政策问答主力（4B 检索矩阵里 rank8 LoRA 的训练集）"},
    {"id": "lora_empathy", "group": "对齐 · DPO/LoRA", "name": "安抚话术 LoRA 集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/lora_airbnb_empathy.jsonl", "count": 510,
     "source": "DPO 对去 rejected 侧展开", "use": "六候选之一：共情语气微调（MLX 四 adapter 之一）"},
    {"id": "lora_refund", "group": "对齐 · DPO/LoRA", "name": "退款场景 LoRA 集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/lora_airbnb_refund.jsonl", "count": 835,
     "source": "退款相关帮助文章定向蒸馏", "use": "六候选之一：高频场景专项——验证「窄数据窄场景」的性价比"},
    {"id": "lora_identity", "group": "对齐 · DPO/LoRA", "name": "身份认知 LoRA 集", "kind": "jsonl",
     "path": "~/Projects/llm-training-lab/dataset/lora_identity.jsonl", "count": 50,
     "source": "minimind 官方身份数据", "use": "六候选之一：「你是谁」——50 条就够改身份，LoRA 容量天花板的另一面实证"},
    {"id": "x_guardrail", "group": "对齐 · DPO/LoRA", "name": "拒答护栏 LoRA 集", "kind": "jsonl",
     "path": os.path.join(DATA_DIR_, "airbnb_x/sft_guardrail.jsonl"),
     "source": "X 对话 → build_guardrail.py 构造", "use": "六候选之一：guardrail——越界请求的拒答样本（编排路由器安全层）"},
    # 原始语料
    {"id": "help_raw", "group": "原始语料", "name": "帮助中心原文（990 篇）", "kind": "dir",
     "path": os.path.join(DATA_DIR_, "airbnb_help/raw"),
     "source": "Airbnb 帮助中心抓取（fetch_help.py）", "use": "三层语料库第一层的原料；也是 RAG 向量库的本体——kb 就是这批 md"},
    {"id": "help_raw_ica", "group": "原始语料", "name": "ICA 改写原文（977 篇）", "kind": "dir",
     "path": os.path.join(DATA_DIR_, "airbnb_help/raw_ica"),
     "source": "ica_transform.py 逐篇改写", "use": "知识表征实验的对照组：同一知识换一种写法，检索命中率与训练效果的差异来源"},
    {"id": "x_pages", "group": "原始语料", "name": "X 抓取页（30 页）", "kind": "dir",
     "path": os.path.join(DATA_DIR_, "airbnb_x/raw_pages"),
     "source": "fetch_x_dialogs.py 抓取", "use": "客服对话的原始落盘——清洗前留档，出错可回溯"},
    {"id": "x_dialogs", "group": "原始语料", "name": "客服对话（原始/清洗）", "kind": "dir2",
     "paths": [os.path.join(DATA_DIR_, "airbnb_x/dialogs_raw.jsonl"), os.path.join(DATA_DIR_, "airbnb_x/dialogs_clean.jsonl")],
     "source": "raw_pages → clean_dialogs.py", "use": "510 条真实客服对话：清洗前后对照（数据清洗管线的第一手标本）"},
    {"id": "tech_raw", "group": "原始语料", "name": "工程博客原文（50 篇）", "kind": "dir",
     "path": os.path.join(DATA_DIR_, "airbnb_tech/raw"),
     "source": "Airbnb engineering blog 抓取", "use": "面试叙事弹药原库：EBR 检索/评测驱动开发等文章都在这里"},
    {"id": "jobs_raw", "group": "原始语料", "name": "JD 原文（201 个）", "kind": "dir",
     "path": os.path.join(DATA_DIR_, "airbnb_jobs/raw"),
     "source": "Airbnb careers 抓取（fetch_jobs.py）", "use": "JD 词频分析原料——「MLE 岗到底要什么」的证据链"},
    {"id": "ica_paper", "group": "原始语料", "name": "ICA 论文文本", "kind": "txt",
     "path": os.path.join(DATA_DIR_, "airbnb_papers/ica_paper.txt"),
     "source": "论文 PDF → 文本", "use": "ICA 知识表征实验的理论依据"},
    # 评测档案
    {"id": "retrieval_bench", "group": "评测档案", "name": "检索命中评测（30 题）", "kind": "report",
     "path": os.path.join(MLXLAB, "retrieval_bench.json"),
     "source": "自建评测集：30 个真实用户问题", "use": "「规模×检索质量」矩阵的检索侧——每题的命中标题与命中层全记录"},
    {"id": "vec_bench", "group": "评测档案", "name": "RAG 答题评测（30 题）", "kind": "report",
     "path": os.path.join(MLXLAB, "vec_bench.json"),
     "source": "同 30 题 × 向量检索管线", "use": "矩阵的答题侧：flat/rag 各配置的 judge 分与逐题明细"},
    {"id": "eval_report", "group": "评测档案", "name": "minimind 四版对照评测", "kind": "report",
     "path": "~/Projects/llm-training-lab/out/eval_report.json",
     "source": "eval_compare.py 产出", "use": "四版模型同题对照：基座/SFT/LoRA/DPO 的 3 问回答全记录"},
]

# whitelisted jobs: key -> argv + cwd  (no user input ever reaches the shell)
JOBS = {
    "gen_minimind_data": {
        "argv": [VENV_PY, os.path.join(ROOT, "gen_dashboard_data.py")],
        "cwd": ROOT,
    },
    "nanogpt_train": {
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "train.py"),
                 os.path.join(NANOGPT, "config", "train_shakespeare_char.py"),
                 "--device=mps", "--compile=False", "--max_iters=5000",
                 "--log_interval=50", "--eval_iters=50", "--eval_interval=500",
                 "--batch_size=32"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "nanogpt_shakespeare.log"),
    },
    "nanogpt_sample": {
        # CPU 推理：torch 2.6 在 MPS 上 torch.load ckpt 会炸（torch.mps.current_device 缺失）
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "sample.py"),
                 "--out_dir=out-shakespeare-char", "--max_new_tokens=300", "--num_samples=1",
                 "--device=cpu"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "nanogpt_sample.log"),
    },
    "nanogpt_tangshi_train": {
        # 400 步小配方：唐诗 24.5k tokens 过拟合极快（val 从 step 500 起一路恶化，
        # 5000 步全靠 val<best 才存 ckpt 会一个都存不上——val 最优点在极早期）
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "train.py"),
                 os.path.join(NANOGPT, "config", "train_tangshi_char.py"),
                 "--device=mps", "--compile=False", "--max_iters=400",
                 "--lr_decay_iters=400", "--log_interval=50", "--eval_iters=50",
                 "--eval_interval=50", "--always_save_checkpoint=True",
                 "--batch_size=32"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "nanogpt_tangshi.log"),
    },
    "nanogpt_tangshi_sample": {
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "sample.py"),
                 "--out_dir=out-tangshi-char", "--max_new_tokens=200", "--num_samples=1",
                 "--device=cpu"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "nanogpt_tangshi_sample.log"),
    },
    "eval_compare": {
        "argv": [VENV_PY, "-u", os.path.join(ROOT, "eval_compare.py")],
        "cwd": ROOT,
        "logfile": os.path.join(LOG_DIR, "eval_compare.log"),
    },
    "lora_verify": {
        # 挂载 vs merge vs 基座 三形态对照，全程 CPU（不抢 MPS 训练）
        "argv": [VENV_PY, "-u", os.path.join(ROOT, "verify_lora_mount.py")],
        "cwd": ROOT,
        "logfile": os.path.join(LOG_DIR, "lora_verify.log"),
    },
    "quantangshi_train": {
        # dtype=float32：MPS bf16 训练中段必突发跳升（莎翁 5000 步历史曲线实锤
        # step1500 1.58→2.94；全唐诗五轮全爬）——大词表 loss 尺度大炸得更彻底
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "train.py"),
                 os.path.join(NANOGPT, "config", "train_quantangshi_char.py"),
                 "--device=mps", "--compile=False", "--dtype=float32"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "quantangshi_train.log"),
    },
    "quantangshi_sample": {
        "argv": [VENV_PY, "-u", os.path.join(NANOGPT, "sample.py"),
                 "--out_dir=out-quantangshi-char", "--max_new_tokens=300", "--num_samples=2",
                 "--start='春'", "--device=cpu"],
        "cwd": NANOGPT,
        "logfile": os.path.join(LOG_DIR, "quantangshi_sample.log"),
    },
}

_job_lock = threading.Lock()
_job = {"key": None, "last_key": None, "started": None, "tail": deque(maxlen=80)}


def tail_file(path, n=15):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 20000))
            lines = f.read().decode(errors="replace").strip().splitlines()
        return lines[-n:]
    except OSError:
        return []


def stage_status(pg):
    """minimind 六步流水线状态：done / running / queued + 详情文案，供流水线 SVG 动态渲染"""
    out_dir = os.path.expanduser("~/Projects/llm-training-lab/out")

    def has(f):
        return os.path.isfile(os.path.join(out_dir, f))

    def three(running, done_file, done_detail, run_detail):
        if running:
            return ("running", run_detail)
        if has(done_file):
            return ("done", done_detail)
        return ("queued", "排队")

    sft_running = bool(pg("train_full_sft"))
    sft_detail = "跑着"
    if sft_running:
        tail = tail_file(os.path.join(LOG_DIR, "sft_run1.log"), 1)
        m = re.search(r"\((\d+)/(\d+)\)", tail[-1]) if tail else None
        if m:
            sft_detail = f"跑着 · {m.group(1)}/{m.group(2)}"

    pre_st, pre_detail = three(bool(pg("train_pretrain")), "pretrain_512.pth",
                               "底模型 · loss 2.17", "跑着")
    sft_st, sft_status_detail = three(sft_running, "full_sft_512.pth",
                                      "会对话了", sft_detail)
    lora_files = sorted(f[:-4] for f in os.listdir(out_dir)
                        if f.startswith("lora_") and f.endswith(".pth")) if os.path.isdir(out_dir) else []
    if bool(pg("train_lora")):
        lora_st, lora_detail = "running", "跑着"
    elif lora_files:
        lora_st, lora_detail = "done", "adapter：" + "、".join(lora_files)
    else:
        lora_st, lora_detail = "queued", "排队"
    dpo_st, dpo_detail = three(bool(pg("train_dpo")), "dpo_512.pth",
                               "答得更准", "跑着")

    eval_st = ("done" if has("eval_report.json")
               else ("running" if bool(pg("eval_compare")) else "queued"))
    eval_detail = ("四版对照 · 3 问" if has("eval_report.json") else "排队")
    return [
        {"id": "tok", "st": "done", "detail": "6400 词表"},
        {"id": "pre", "st": pre_st, "detail": pre_detail},
        {"id": "sft", "st": sft_st, "detail": sft_status_detail},
        {"id": "lora", "st": lora_st, "detail": lora_detail},
        {"id": "dpo", "st": dpo_st, "detail": dpo_detail},
        {"id": "eval", "st": eval_st, "detail": eval_detail},
    ]


# ── 数据档案：条数缓存（进程内；文件定稿不变，首刷后免费） ──
_count_cache = {}
_TRUNC = 600          # jsonl 单条 content 截断长度
_FILE_TRUNC = 9000    # 目录单文件 / report 预览截断


def _resolve(ds):
    """注册表 path 展开为绝对路径，并做目录围栏校验"""
    p = os.path.expanduser(ds["path"])
    fence = os.path.expanduser("~") + os.sep
    return p if os.path.abspath(p).startswith(fence) else None


def _count_jsonl(path):
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return None
    key = (path, mtime)   # 重训重写 jsonl 后旧计数自动失效
    if key in _count_cache:
        return _count_cache[key]
    n = 0
    try:
        with open(path, "rb") as f:
            for _ in f:
                n += 1
    except OSError:
        return None
    _count_cache[key] = n
    return n


def _fmt_size(nbytes):
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < 1024 or unit == "GB":
            return f"{nbytes:.1f}{unit}" if unit != "B" else f"{nbytes}B"
        nbytes /= 1024


def _dir_stat(path):
    """目录条目数与总字节（一层，跳过隐藏/缓存）"""
    nf, nb = 0, 0
    try:
        for name in os.listdir(path):
            if name.startswith(".") or name == "__pycache__":
                continue
            fp = os.path.join(path, name)
            if os.path.isfile(fp):
                nf += 1
                nb += os.path.getsize(fp)
    except OSError:
        pass
    return nf, nb


def data_list():
    """全部数据集元信息：条数/大小实时统计（大集写死的除外）"""
    out = []
    for ds in DATASETS:
        item = dict(ds)
        item.pop("paths", None)
        p = _resolve(ds) if ds["kind"] != "dir2" else os.path.expanduser(ds["paths"][0])
        item["exists"] = bool(p) and (
            os.path.isdir(p) if ds["kind"] == "dir"
            else os.path.isfile(os.path.abspath(p)))
        item["size"] = ""
        item["live_count"] = None
        if item["exists"]:
            if ds["kind"] == "jsonl":
                item["size"] = _fmt_size(os.path.getsize(p))
                item["live_count"] = ds.get("count") or _count_jsonl(p)
            elif ds["kind"] == "dir":
                nf, nb = _dir_stat(p)
                item["size"] = f"{nf} 个文件 · {_fmt_size(nb)}"
            elif ds["kind"] == "dir2":
                sizes = [os.path.getsize(q) for q in ds["paths"] if os.path.isfile(os.path.expanduser(q))]
                item["size"] = f"{len(ds['paths'])} 个文件 · {_fmt_size(sum(sizes))}"
                item["live_count"] = ds.get("count") or _count_jsonl(os.path.expanduser(ds["paths"][0]))
            else:
                item["size"] = _fmt_size(os.path.getsize(p))
        out.append(item)
    return out


def data_preview(ds, skip=0, n=5, file=None):
    """按 kind 分流预览。返回 dict 供前端渲染"""
    kind = ds["kind"]
    if kind == "dir2":
        p = None   # 双文件对照走各自 paths，不共用 path
    else:
        p = _resolve(ds)
        if not p:
            return {"error": "path missing"}
    if kind == "jsonl":
        p = os.path.abspath(p)
        items, i, total = [], 0, _count_jsonl(p) or 0
        with open(p, "rb") as f:
            for line in f:
                if i >= skip and len(items) < n:
                    try:
                        obj = json.loads(line)
                        _truncate_obj(obj, _TRUNC)
                        items.append(obj)
                    except json.JSONDecodeError:
                        items.append({"raw": line.decode(errors="replace")[:_TRUNC]})
                i += 1
                if i >= skip + n:
                    break
        return {"kind": kind, "skip": skip, "items": items, "total": total}
    if kind in ("dir", "dir2"):
        if kind == "dir2":
            # 双文件对照：两份各取前 2 条
            out = {"kind": "dir2", "files": []}
            for q in ds["paths"]:
                q = os.path.abspath(os.path.expanduser(q))
                rows = []
                try:
                    with open(q, "rb") as f:
                        for j, line in enumerate(f):
                            if j >= 2:
                                break
                            obj = json.loads(line)
                            _truncate_obj(obj, _TRUNC)
                            rows.append(obj)
                except (OSError, json.JSONDecodeError, ValueError):
                    pass
                out["files"].append({"name": os.path.basename(q), "rows": rows,
                                     "count": _count_jsonl(q)})
            return out
        # 目录：文件列表（可带 ?file= 看单文件）
        if file:
            fp = os.path.normpath(os.path.join(p, file))
            # 词法围栏 + realpath 围栏：目录内 symlink 指向外部文件时后者必越界
            if not fp.startswith(os.path.abspath(p) + os.sep) \
                    or not os.path.isfile(fp) \
                    or not os.path.realpath(fp).startswith(os.path.realpath(p) + os.sep):
                return {"error": "bad file"}
            ext = fp.rsplit(".", 1)[-1]
            if ext == "pkl":
                return {"kind": "file", "name": file, "note": "二进制 pickle（词表映射），不预览内容", "text": ""}
            if ext in ("bin",):
                with open(fp, "rb") as f:
                    head = f.read(64)
                sizeb = os.path.getsize(fp)
                return {"kind": "file", "name": file,
                        "note": f"二进制 token 流（uint16），大小 {_fmt_size(sizeb)}；hex 头：{head[:16].hex()}",
                        "text": ""}
            with open(fp, "rb") as f:
                text = f.read(_FILE_TRUNC).decode(errors="replace")
            if os.path.getsize(fp) > _FILE_TRUNC:
                text += f"\n…（截断，共 {_fmt_size(os.path.getsize(fp))}）"
            return {"kind": "file", "name": file, "text": text}
        names = sorted(fn for fn in os.listdir(p)
                       if not fn.startswith(".") and fn != "__pycache__")
        total = len(names)
        files = [{"name": nm, "size": _fmt_size(os.path.getsize(os.path.join(p, nm)))}
                 for nm in names[skip:skip + n]]
        return {"kind": "dir", "skip": skip, "files": files, "total": total}
    # txt / report：文本或 pretty json 截断
    p = os.path.abspath(p)
    try:
        with open(p, "rb") as f:
            raw = f.read(_FILE_TRUNC * 2)
    except OSError:
        return {"error": "not found"}
    if kind == "report":
        try:
            text = json.dumps(json.loads(raw.decode(errors="replace")), ensure_ascii=False, indent=1)
        except (ValueError, json.JSONDecodeError):
            text = raw.decode(errors="replace")
    else:
        text = raw.decode(errors="replace")
    if len(text) > _FILE_TRUNC:   # 按字符判截：中文文件按字节判会虚报「截断」
        text = text[:_FILE_TRUNC] + f"\n…（截断，文件共 {_fmt_size(os.path.getsize(p))}）"
    return {"kind": kind, "name": os.path.basename(p), "text": text}


def _truncate_obj(obj, limit):
    """就地截断长字符串字段，防止单条 1MB 炸页面"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and len(v) > limit:
                obj[k] = v[:limit] + f"…（截 {len(v)} 字）"
            else:
                _truncate_obj(v, limit)
    elif isinstance(obj, list):
        for v in obj:
            _truncate_obj(v, limit)


def run_job(key):
    """Run a whitelisted job in a background thread, collecting stdout tail."""
    spec = JOBS[key]
    logfile = spec.get("logfile")

    def worker():
        proc = subprocess.Popen(
            spec["argv"], cwd=spec["cwd"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        if logfile:
            lf = open(logfile, "w")
        with _job_lock:
            _job["key"] = key
            _job["last_key"] = key
            _job["started"] = time.time()
            _job["tail"].clear()
        for line in proc.stdout:
            _job["tail"].append(line.rstrip())
            if logfile:
                lf.write(line)
                lf.flush()
        proc.wait()
        if logfile:
            lf.close()
        with _job_lock:
            _job["tail"].append(f"[exit {proc.returncode}]")
            _job["key"] = None

    threading.Thread(target=worker, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # quiet

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _interview_review(self, body):
        # 面试演练 AI 批改：judge_quiz.py 同款 deepseek 三档判卷（知识在 lora.md，问法在题库）
        q, ref, ans = (str(body.get(k, "")).strip() for k in ("q", "ref", "ans"))
        if not q or not ans:
            self._json({"error": "q/ans 为空"}, 400)
            return
        sys_prompt = (
            "你是 LLM 训练工程岗位的严格面试官。给你：面试题、参考要点、候选人回答。"
            "对照要点评分：2=关键要点都答到且无错误；1=答到部分要点或方向正确但缺深度；"
            "0=有事实错误/编造/答非所问。数字错误按 0 分处理。"
            '只输出 JSON：{"score": n, "comment": "两三句点评：先说答到了什么，再指出缺失或错误的要点"}')
        try:
            conf = json.load(open(os.path.expanduser("~/.claude/settings.json")))["env"]
            api = conf["OPENAI_API_BASE"].rstrip("/") + "/chat/completions"
            req = urllib.request.Request(
                api, data=json.dumps({
                    "model": conf.get("OPENAI_MODEL", "deepseek-chat"),
                    "messages": [{"role": "system", "content": sys_prompt},
                                 {"role": "user", "content":
                                  f"面试题：{q}\n\n参考要点：{ref}\n\n候选人回答：{ans}"}],
                    "temperature": 0}).encode(),
                headers={"Authorization": f"Bearer {conf['OPENAI_API_KEY']}",
                         "Content-Type": "application/json"})
            # 本地直连兜底（ProxyHandler({}) 屏蔽系统代理）；公司网 DNS 劫持 deepseek 时，
            # 在 settings.json env 设 OPENAI_PROXY=http://127.0.0.1:7890 走代理绕行
            handlers = [urllib.request.ProxyHandler(
                {"https": conf["OPENAI_PROXY"]}) if conf.get("OPENAI_PROXY") else urllib.request.ProxyHandler({})]
            opener = urllib.request.build_opener(*handlers)
            with opener.open(req, timeout=120) as r:
                txt = json.loads(r.read())["choices"][0]["message"]["content"]
            m = re.search(r"\{[\s\S]*\}", txt)
            self._json(json.loads(m.group()) if m else {"error": "judge 输出解析失败: " + txt[:80]})
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {e}"}, 502)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            pg = lambda pat: subprocess.run(
                ["pgrep", "-f", pat], capture_output=True, text=True).stdout.strip()
            snaps = []
            snap_dir = os.path.join(ROOT, "snapshots")
            if os.path.isdir(snap_dir):
                snaps = sorted(os.listdir(snap_dir))
            with _job_lock:
                job = {"key": _job["key"], "last_key": _job["last_key"],
                       "started": _job["started"], "tail": list(_job["tail"])[-10:]}
            self._json({
                "minimind_running": bool(pg("train_pretrain")),
                "nanogpt_running": bool(pg("nanoGPT/train.py") or pg("nanogpt/train.py")),
                "log_tail": tail_file(TRAIN_LOG, 8),
                "snapshots": snaps,
                "job": job,
                "stages": stage_status(pg),
            })
        elif path == "/api/eval":
            fpath = os.path.join(os.path.dirname(ROOT), "out", "eval_report.json")
            try:
                with open(fpath, encoding="utf-8") as f:
                    self._json(json.load(f))
            except OSError:
                self._json({"models": {}})
        elif path == "/api/lora_mount":
            fpath = os.path.join(os.path.dirname(ROOT), "out", "lora_mount_report.json")
            try:
                with open(fpath, encoding="utf-8") as f:
                    self._json(json.load(f))
            except OSError:
                self._json({})
        elif path == "/api/mlx_eval":
            fpath = os.path.expanduser("~/Projects/mlx-lab/mlx_eval.json")
            try:
                with open(fpath, encoding="utf-8") as f:
                    self._json(json.load(f))
            except OSError:
                self._json({})
        elif path == "/api/mlx_night":
            # 夜战六候选聚合：A/B 对照、技能评测、编排 demo、DPO 对照与 margin
            base = os.path.expanduser("~/Projects/mlx-lab")
            names = ["mlx_eval_ab.json", "mlx_eval_skill.json",
                     "orchestrator_demo.json", "mlx_eval_dpo.json",
                     "dpo_margin.json",
                     # 基座升级 + 检索矩阵（2026-11-30）：五行矩阵 / 命中率 / 4B DPO
                     "rag_vs_lora_report.json", "rag_vs_lora_report_4b.json",
                     "rag_vs_lora_report_4b_top4.json",
                     "rag_vs_lora_report_4b_vec4.json", "rag_vs_lora_report_4b_vec6.json",
                     "retrieval_bench.json", "vec_bench.json",
                     "dpo_margin_4b.json", "mlx_eval_dpo_4b.json"]
            out = {}
            for n in names:
                try:
                    with open(os.path.join(base, n), encoding="utf-8") as f:
                        out[n[:-5]] = json.load(f)
                except OSError:
                    out[n[:-5]] = {}
            self._json(out)
        elif path == "/api/notes":
            try:
                with open(NOTES, encoding="utf-8") as f:
                    self._json({"notes": f.read()})
            except OSError:
                self._json({"notes": "(lab_notes.md not found)"})
        elif path == "/api/joblog":
            qs = dict(p.split("=", 1) for p in self.path.split("?", 1)[-1].split("&") if "=" in p)
            key = qs.get("key", "")
            spec = JOBS.get(key)
            if not spec or "logfile" not in spec:
                self._json({"error": "unknown key"}, 404)
                return
            self._json({"tail": tail_file(spec["logfile"], 25)})
        elif path == "/api/data/list":
            try:
                self._json({"datasets": data_list()})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        elif path == "/api/data/preview":
            # qs/IO 全兜底：断连会让前端 fetch 直接抛异常，页面静默卡死（无 query 时 [1] 曾 IndexError）
            try:
                qs = dict(p.split("=", 1) for p in self.path.split("?", 1)[-1].split("&") if "=" in p)
                from urllib.parse import unquote_plus   # URLSearchParams 把空格编成 +，unquote 不还原
                ds = next((d for d in DATASETS if d["id"] == qs.get("id")), None)
                if not ds:
                    self._json({"error": "unknown id"}, 404)
                    return
                try:
                    skip = max(0, int(qs.get("skip", "0")))
                    n = min(999, max(1, int(qs.get("n", "5"))))
                except ValueError:
                    skip, n = 0, 5
                self._json(data_preview(ds, skip=skip, n=n,
                                        file=unquote_plus(qs.get("file", "")) or None))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        elif path == "/healthz":
            self._json({"ok": True})
        else:
            self.serve_static(path)

    def do_POST(self):
        if self.path not in ("/api/run", "/api/interview/review"):
            self._json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
            return
        if self.path == "/api/interview/review":
            self._interview_review(body)
            return
        key = body.get("key")
        if key not in JOBS:
            self._json({"error": "unknown job key"}, 404)
            return
        with _job_lock:
            if _job["key"] is not None:
                self._json({"error": f"job '{_job['key']}' still running"}, 409)
                return
        run_job(key)
        self._json({"ok": True, "started": key})

    def serve_static(self, path):
        fname = path.lstrip("/") or "index.html"
        fpath = os.path.normpath(os.path.join(STATIC, fname))
        if not fpath.startswith(STATIC):  # path traversal guard
            self.send_error(403)
            return
        if not os.path.isfile(fpath):
            self.send_error(404)
            return
        ctype = {"html": "text/html", "js": "application/javascript", "css": "text/css",
                 "json": "application/json", "png": "image/png", "md": "text/plain",
                 "pkl": "application/octet-stream"}.get(fname.rsplit(".", 1)[-1], "text/plain")
        with open(fpath, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"learning console on http://127.0.0.1:{PORT}")
    srv.serve_forever()
