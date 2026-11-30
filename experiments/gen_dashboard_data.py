#!/usr/bin/env python3
"""生成 dashboard 数据：解析训练 log + 对每个快照做生成 → dashboard/data.js
可反复重跑：快照目录多一个文件就重跑一次，页面刷新即见新数据。
用法：~/Projects/llm-training-lab/.venv/bin/python gen_dashboard_data.py
"""
import os, re, glob, json, torch

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
LOG = os.path.join(BASE, "logs", "pretrain_run1.log")
SNAP_DIR = os.path.join(BASE, "snapshots")
OUT = os.path.join(BASE, "dashboard", "data.js")
sys_path = os.path.join(ROOT)
import sys
sys.path.append(sys_path)
from model.model_minimind import MiniMindConfig, MiniMindForCausalLM
from transformers import AutoTokenizer

# ── 1. 解析 log：step/loss/lr ──
curve = []
pat = re.compile(r"Epoch:\[1/1\]\((\d+)/(\d+)\), loss: ([\d.]+),.*lr: ([\d.]+)")
with open(LOG) as f:
    for line in f:
        m = pat.search(line)
        if m:
            curve.append({"step": int(m.group(1)), "total": int(m.group(2)),
                          "loss": float(m.group(3)), "lr": float(m.group(4))})

# ── 2. 第 0 天：随机基线（实验 0 的实测输出） ──
PROMPTS = [
    {"prompt": "中国的首都是", "tag": "常识接龙"},
    {"prompt": "今天天气", "tag": "日常接龙"},
    {"prompt": "Once upon a time", "tag": "英文接龙"},
    {"prompt": "请帮我写一首关于春天的诗", "tag": "指令跟随（预训练模型大概率不会）"},
]
day0 = [{"prompt": p["prompt"], "tag": p["tag"],
         "text": t, "src": "随机初始化权重（实验 0 实测）"} for p, t in zip(PROMPTS, [
    "中国的首都是 break break break loop loop loop loop loop loop loop loop loop loop loop",
    "今天天气乐意乐意乐意乐意乐意乐意乐意",
    "Once upon a time输入输入输入输入输入输入输入 hy hy hy hy hy hy hy hy",
    "请帮我写一首关于春天的诗的，，，，，的的的",
])]

# ── 3. 每个快照做生成 ──
tok = AutoTokenizer.from_pretrained(os.path.join(ROOT, "model"))
cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
model = MiniMindForCausalLM(cfg).to("mps").eval()

def gen(weight_path, label):
    sd = torch.load(weight_path, map_location="cpu")
    model.load_state_dict(sd, strict=False)
    results = []
    for p in PROMPTS:
        ids = tok.encode(p["prompt"], return_tensors="pt").to("mps")
        with torch.no_grad():
            out = model.generate(input_ids=ids, max_new_tokens=50, do_sample=False,
                                 pad_token_id=tok.eos_token_id or 0)
        results.append({"prompt": p["prompt"], "tag": p["tag"],
                        "text": tok.decode(out[0], skip_special_tokens=True)[:120],
                        "src": label})
    return results

evolution = day0
snaps = sorted(glob.glob(os.path.join(SNAP_DIR, "*.pth")))
for sp in snaps:
    label = "训练中 checkpoint：" + os.path.basename(sp).replace("pretrain_512_", "step≈").replace(".pth", "")
    try:
        evolution += gen(sp, label)
    except Exception as e:
        print(f"跳过 {sp}: {e}")

# 最终权重（训练完成后出现）
final_w = os.path.join(ROOT, "out", "pretrain_512.pth")
if os.path.exists(final_w) and (not snaps or os.path.getmtime(final_w) > os.path.getmtime(snaps[-1])):
    evolution += gen(final_w, "预训练完成权重（1 epoch 结束）")

data = {"curve": curve, "evolution": evolution, "updated": __import__("time").strftime("%H:%M:%S")}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w") as f:
    f.write("window.DASH_DATA = " + json.dumps(data, ensure_ascii=False) + ";")
print(f"✅ data.js: curve {len(curve)} 点, evolution {len(evolution)} 组（快照 {len(snaps)} 个）")
