#!/usr/bin/env python3
"""Smoke test: airbnb policy LoRA mounted vs base, same 5 policy questions as MLX eval."""
import json
import os
import sys

import torch
from transformers import AutoTokenizer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from model.model_minimind import MiniMindConfig, MiniMindForCausalLM
from model.model_lora import apply_lora, load_lora
from trainer.trainer_utils import setup_seed

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'out')
QUESTIONS = [
    '入住后发现房源和描述不符，怎么申请退款？',
    '房东可以单方面取消我的订单吗？',
    'AirCover 四海无忧保障都包括什么？',
    '我住的地方突然不能住了，爱彼迎怎么赔？',
    '预订后多久能免费取消？',
]


def load_model(lora_name=None, rank=16):
    cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
    model = MiniMindForCausalLM(cfg)
    sd = torch.load(os.path.join(OUT, 'full_sft_512.pth'),
                    map_location='cpu', weights_only=True)
    model.load_state_dict(sd, strict=True)
    if lora_name:
        apply_lora(model, rank=rank)
        load_lora(model, os.path.join(OUT, lora_name))
    return model.eval()


def generate(model, tok, prompt, max_new=120):
    ids = tok(prompt, return_tensors='pt').input_ids
    with torch.no_grad():
        out = model.generate(ids, max_new_tokens=max_new, do_sample=True,
                             top_k=64, top_p=0.9, temperature=0.6,
                             pad_token_id=tok.eos_token_id)
    return tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True).replace('�', '').strip()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--adapter', default='lora_airbnb_policy_512.pth')
    ap.add_argument('--rank', type=int, default=16)
    ap.add_argument('--out', default='airbnb_policy_smoke.json')
    args = ap.parse_args()

    tok = AutoTokenizer.from_pretrained(os.path.join(HERE, '..', 'model'))
    base = load_model()
    mounted = load_model(args.adapter, rank=args.rank)

    report = {'rows': []}
    for q in QUESTIONS:
        p = tok.apply_chat_template([{'role': 'user', 'content': q}],
                                    tokenize=False, add_generation_prompt=True)
        row = {'q': q}
        for k, m in [('base', base), ('mounted', mounted)]:
            setup_seed(42)
            row[k] = generate(m, tok, p)
            print(f'Q: {q}\n  [{k}] {row[k][:100]}\n', flush=True)
        report['rows'].append(row)

    json.dump(report, open(os.path.join(OUT, args.out), 'w'),
              ensure_ascii=False, indent=1)
    print(f'report -> out/{args.out}')


if __name__ == '__main__':
    main()
