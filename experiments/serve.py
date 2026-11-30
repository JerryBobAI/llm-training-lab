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
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8790
ROOT = os.path.dirname(os.path.abspath(__file__))            # ~/Projects/minimind/experiments
STATIC = os.path.join(ROOT, "dashboard")
VENV_PY = os.path.expanduser("~/Projects/minimind/.venv/bin/python")
TRAIN_LOG = os.path.join(ROOT, "logs", "pretrain_run1.log")
NOTES = os.path.join(ROOT, "lab_notes.md")
LOG_DIR = os.path.join(ROOT, "logs")

NANOGPT = os.path.expanduser("~/Projects/nanogpt")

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
    out_dir = os.path.expanduser("~/Projects/minimind/out")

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
            qs = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&") if "=" in p)
            key = qs.get("key", "")
            spec = JOBS.get(key)
            if not spec or "logfile" not in spec:
                self._json({"error": "unknown key"}, 404)
                return
            self._json({"tail": tail_file(spec["logfile"], 25)})
        elif path == "/healthz":
            self._json({"ok": True})
        else:
            self.serve_static(path)

    def do_POST(self):
        if self.path != "/api/run":
            self._json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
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
