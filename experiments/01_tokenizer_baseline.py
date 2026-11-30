#!/usr/bin/env python3
"""实验 0：tokenizer 切词观察 + 随机权重基线输出。
产出追加到 lab_notes.md 的实验 0 小节。用 venv python 跑：~/Projects/llm-training-lab/.venv/bin/python
"""
import os, sys, torch
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from transformers import AutoTokenizer
from model.model_minimind import MiniMindConfig, MiniMindForCausalLM

torch.manual_seed(42)
tok = AutoTokenizer.from_pretrained(os.path.join(os.path.dirname(__file__), '..', 'model'))

# ── 1. tokenizer 切词观察：4 类代表样本 ──
samples = [
    ("中文长句", "大语言模型通过预测下一个词来学习语言规律。"),
    ("英文", "Large language models learn by predicting the next token."),
    ("中英混排+数字", "2026年 Apple M5 Pro 有 20 核 GPU，内存 64GB。"),
    ("特殊标记", "<think>先想一想</think>答案是 B"),
]
lines = ["\n### tokenizer 切词观察", "", "| 样本 | 字符数 | token 数 | 压缩比(字符/token) |", "|---|---|---|---|"]
for name, text in samples:
    ids = tok.encode(text)
    ratio = len(text) / len(ids)
    lines.append(f"| {name} | {len(text)} | {len(ids)} | {ratio:.2f} |")
lines.append("")
demo = samples[0][1]
tokens = tok.convert_ids_to_tokens(tok.encode(demo))
lines.append(f"切词演示（`{demo}`）：")
lines.append("```\n" + " | ".join(repr(t) for t in tokens) + "\n```")
lines.append(f"\n词表大小：{tok.vocab_size}，特殊标记：{[t for t in tok.special_tokens_map.values() if isinstance(t, str)]}")

# ── 2. 随机权重基线：训练前的模型在说什么 ──
lm_config = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
model = MiniMindForCausalLM(lm_config).to("mps").eval()
n_params = sum(p.numel() for p in model.parameters()) / 1e6
lines.append(f"\n### 随机权重基线（{n_params:.1f}M 参数，未训练）")
lines.append("\n「第 0 天」的模型输出——预训练的意义就是从下面的噪声变成能接龙的模型：\n")
for prompt in ["中国的首都是", "Once upon a time", "今天天气"]:
    ids = tok.encode(prompt, return_tensors="pt").to("mps")
    with torch.no_grad():
        out = model.generate(
            input_ids=ids, max_new_tokens=40, do_sample=False,
            pad_token_id=tok.eos_token_id or 0,
        )
    text = tok.decode(out[0], skip_special_tokens=True)
    lines.append(f"- **prompt**: `{prompt}` → `{text[:80]}`")

report = "\n".join(lines)
print(report)
with open(os.path.join(os.path.dirname(__file__), "lab_notes.md"), "a") as f:
    f.write(report + "\n\n---\n")
print("\n✅ 已追加到 lab_notes.md")
