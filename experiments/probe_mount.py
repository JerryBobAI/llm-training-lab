#!/usr/bin/env python3
"""Root-cause probe: why mount-LoRA showed no effect while merge-LoRA worked.

Compare logits (not sampled text) across four configurations:
  A. base (full_sft weights)
  B. mounted: apply_lora + load_lora(identity)
  C. merged: full_sft_lora_merged_512.pth
  D. mount-without-apply sanity: load_lora on model without apply_lora (silent no-op check)
"""
import os
import sys
import torch
from transformers import AutoTokenizer

sys.path.insert(0, "/Users/baoxiehao/Projects/llm-training-lab")
from model.model_minimind import MiniMindConfig, MiniMindForCausalLM
from model.model_lora import apply_lora, load_lora

ROOT = "/Users/baoxiehao/Projects/llm-training-lab"
os.chdir(ROOT)
DEV = "cpu"
PROMPT = "你有什么特长？"

tok = AutoTokenizer.from_pretrained("model")
inputs = tok.apply_chat_template([{"role": "user", "content": PROMPT}],
                                 tokenize=False, add_generation_prompt=True)
ids = tok(inputs, return_tensors="pt").input_ids.to(DEV)


def build():
    m = MiniMindForCausalLM(MiniMindConfig(hidden_size=512, num_hidden_layers=8))
    m.load_state_dict(torch.load("out/full_sft_512.pth", map_location=DEV), strict=True)
    return m.eval().to(DEV)


def logits_of(m):
    with torch.no_grad():
        return m(ids).logits[0, -1].float()


base = build()
lg_base = logits_of(base)
print(f"base logits norm: {lg_base.norm():.4f}")

# --- B: mounted ---
m_mount = build()
apply_lora(m_mount, rank=16)
load_lora(m_mount, "out/lora_identity_512.pth")
# check B matrices actually loaded
norms = [m.lora.B.weight.norm().item()
         for n, m in m_mount.named_modules() if hasattr(m, "lora")]
n_layers = len(norms)
print(f"mounted: {n_layers} LoRA modules, B-norm min/mean/max = "
      f"{min(norms):.4f}/{sum(norms)/len(norms):.4f}/{max(norms):.4f}")
lg_mount = logits_of(m_mount)
diff_bm = (lg_mount - lg_base).abs().max().item()
print(f"mounted vs base: max|Δlogits| = {diff_bm:.6f}")
top5 = lg_mount.topk(5).indices.tolist()
top5b = lg_base.topk(5).indices.tolist()
print(f"base top5 tokens: {tok.decode(top5b)}")
print(f"mount top5 tokens: {tok.decode(top5)}")

# --- C: merged ---
m_merge = MiniMindForCausalLM(MiniMindConfig(hidden_size=512, num_hidden_layers=8))
m_merge.load_state_dict(torch.load("out/full_sft_lora_merged_512.pth",
                                   map_location=DEV), strict=True)
m_merge = m_merge.eval().to(DEV)
lg_merge = logits_of(m_merge)
print(f"merged vs base: max|Δlogits| = {(lg_merge - lg_base).abs().max().item():.6f}")
print(f"merged vs mounted: max|Δlogits| = {(lg_merge - lg_mount).abs().max().item():.6f}")
print(f"merge top5 tokens: {tok.decode(lg_merge.topk(5).indices.tolist())}")

# --- D: silent no-op check ---
m_noop = build()
n_before = sum(1 for _, m in m_noop.named_modules() if hasattr(m, "lora"))
load_lora(m_noop, "out/lora_identity_512.pth")
n_after = sum(1 for _, m in m_noop.named_modules() if hasattr(m, "lora"))
lg_noop = logits_of(m_noop)
print(f"no-apply sanity: lora modules before/after load = {n_before}/{n_after}, "
      f"logits identical to base: {torch.equal(lg_noop, lg_base)}")
